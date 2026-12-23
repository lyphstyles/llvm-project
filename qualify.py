import hashlib, json, os, re, shutil, subprocess, sys
from pathlib import Path as P

def check(ok, detail):
    if not ok: raise ValueError(detail)

def run(*args):
    return subprocess.check_output(args,text=True).strip()

def sha(path):
    h=hashlib.sha256()
    with P(path).open('rb') as f:
        for block in iter(lambda:f.read(1048576),b''): h.update(block)
    return h.hexdigest()

def save(path,obj):
    P(path).write_text(json.dumps(obj,sort_keys=True,indent=2)+'\n')

def members(path):
    result=[]
    with path.open('rb') as f:
        check(f.read(8)==b'!<arch>\n','archive format')
        while True:
            header=f.read(60)
            if not header: break
            check(len(header)==60 and header[-2:]==bytes([96,10]),'member header')
            name=header[:16].decode().strip().rstrip('/')
            size=int(header[48:58])
            data=f.read(size)
            check(len(data)==size,'short member')
            if size%2: f.read(1)
            if name.startswith('#1/'):
                n=int(name[3:])
                name=data[:n].rstrip(b'\0').decode()
                data=data[n:]
            if name.startswith('__.SYMDEF'): continue
            check(data[:12]==bytes.fromhex('cffaedfe0700000103000000') and int.from_bytes(data[12:16],'little')==1,name)
            offset=32
            minimum=[]
            for _ in range(int.from_bytes(data[16:20],'little')):
                cmd=int.from_bytes(data[offset:offset+4],'little')
                length=int.from_bytes(data[offset+4:offset+8],'little')
                check(length>=8 and offset+length<=len(data),'load command')
                if cmd==50:
                    check(int.from_bytes(data[offset+8:offset+12],'little')==1,'platform')
                    minimum.append(int.from_bytes(data[offset+12:offset+16],'little'))
                offset+=length
            check(minimum==[11<<16],(name,minimum))
            result.append([name,hashlib.sha256(data).hexdigest()])
    check(result,'empty component')
    return result

def package():
    p=json.loads(P('profile.json').read_text())
    lib=P('b/lib').resolve()
    archives=[P(a).resolve(strict=True) for a in P('archives.txt').read_text().split()]
    names=P('names.txt').read_text().split()
    check(names==[a.name for a in archives] and len(set(names))==len(names),'closure')
    check(all(a.resolve()==a and a.parent==lib and re.fullmatch(r'libLLVM\w+\.a',a.name) for a in archives),'paths')
    for name in 'Core Analysis Target ExecutionEngine MCJIT Passes Linker IRReader X86AsmParser X86CodeGen AsmPrinter'.split():
        check('libLLVM'+name+'.a' in names,name)
    system=['c++']
    sdk=P(os.environ['SDKROOT']).resolve()
    for item in P('system.txt').read_text().split():
        if item.startswith('-l'): name=item[2:]
        else:
            path=P(item)
            check(path.resolve().parent==sdk/'usr/lib' and re.fullmatch(r'lib\w+\.(tbd|dylib)',path.name),item)
            name=path.stem[3:]
        check(name in 'c++ c++abi System z xml2 edit ncurses iconv m pthread dl compression'.split(),name)
        if name not in system: system.append(name)
    check({'z','xml2'}<=set(system),system)
    reported=system.copy()
    # The selected X86 closure does not include the optional LineEditor.
    # Preserve the approved SDK runtime selection and test both link sets.
    if 'edit' not in reported:
        check('libLLVMLineEditor.a' not in names and (sdk/'usr/lib/libedit.tbd').is_file(),'LibEdit')
        system.append('edit')
    if 'System' not in system: system.append('System')
    check(run('b/bin/llvm-config','--host-target')=='unknown','normalized empty triple')
    cfg={}
    for line in P('b/CMakeCache.txt').read_text().splitlines():
        m=re.fullmatch(r'(\w+):[A-Z]+=(.*)',line)
        if m and m[1].startswith(('LLVM_','CMAKE_OSX_','CMAKE_BUILD_TYPE','BUILD_SHARED_LIBS')): cfg[m[1]]=m[2]
    check(run('b/bin/llvm-config','--version')==p['version'],'version')
    check(run('b/bin/llvm-config','--targets-built')=='X86','targets')
    check(run('b/bin/llvm-config','--has-rtti')=='YES' and run('b/bin/llvm-config','--assertion-mode')=='OFF','ABI')
    out=P('velox-llvm-21.0.0git-macos-x86_64-static')
    md=out/'metadata'
    md.mkdir(parents=True)
    (out/'lib').mkdir()
    archive=out/'lib/libLLVM.a'
    expected=[]
    components=[]
    for a in archives:
        parts=members(a)
        expected.extend(parts)
        components.append([a.name,sha(a),len(parts)])
    subprocess.run(['xcrun','libtool','-static','-o',archive,*archives],check=True)
    check(run('xcrun','lipo','-archs',archive)=='x86_64','aggregate')
    actual=members(archive)
    print('Measured member counts',len(expected),len(actual),flush=True)
    check([x[1] for x in actual]==[x[1] for x in expected],'member mismatch')
    exports=set(run('xcrun','nm','-gUj',archive).splitlines())
    check(len(set(p['symbols']))==170 and set(p['symbols'])<=exports,sorted(set(p['symbols'])-exports))
    probe=P('probe.c')
    probe.write_text('#include <llvm-c/Core.h>\n#include <llvm-c/Target.h>\n#include <llvm-c/TargetMachine.h>\n#include <string.h>\nint main(void){LLVMInitializeAllTargetInfos(); LLVMInitializeAllTargets(); LLVMInitializeAllTargetMCs(); LLVMInitializeAllAsmPrinters(); LLVMInitializeAllAsmParsers(); LLVMTargetRef t=0; char *err=0; char *s=LLVMGetDefaultTargetTriple(); if(!s || *s) return 1; LLVMDisposeMessage(s); return LLVMGetTargetFromTriple("x86_64-apple-darwin",&t,&err) || !t;}\n')
    run('xcrun','clang','-Isrc/llvm/include','-Ib/include','-c',probe,'-o','probe.o')
    run('xcrun','clang++','probe.o','-Wl,-force_load,'+str(archive),*['-l'+x for x in reported],'-o','reported')
    run('./reported')
    run('xcrun','clang++','probe.o','-Wl,-force_load,'+str(archive),*['-l'+x for x in system],'-o','probe')
    check('libLLVM' not in run('otool','-L','probe'),'dynamic LLVM')
    run('./probe')
    headers={}
    for name,pin in p['headers'].items():
        file=P('b/include')/name
        if not file.exists(): file=P('src/llvm/include')/name
        headers[name]=sha(file)
        dest=out/'include/qualified-generated-headers'/name
        dest.parent.mkdir(parents=True,exist_ok=True)
        shutil.copyfile(file,dest)
    save('header-result.json',headers)
    print('Header comparison',[(k,headers[k]) for k in headers if headers[k]!=p['headers'][k]],flush=True)
    check(headers==p['headers'],[x for x in headers if headers[x]!=p['headers'][x]])
    save(md/'build-config.json',dict(llvmConfigSystem=P('system.txt').read_text().split(),normalizedHost='unknown',cache=cfg,components=components,profile=p['target'],version=p['version']))
    save(md/'system-libraries.json',system)
    save(md/'abi-report.json',dict(headers=headers,linkage='static LLVM_BUILD_LLVM_DYLIB undefined',minimum='11.0',host=cfg['LLVM_HOST_TRIPLE'],default=cfg['LLVM_DEFAULT_TARGET_TRIPLE'],probe=run('otool','-L','probe')))
    save(md/'symbols.json',dict(verified=p['symbols'],members=actual,archive=sha(archive)))
    save(md/'provenance.json',dict(revision=p['revision'],tree=p['tree'],workflow=os.environ['GITHUB_SHA'],run=os.environ['GITHUB_RUN_ID'],attempt=os.environ['GITHUB_RUN_ATTEMPT'],repository=os.environ['GITHUB_REPOSITORY'],profile=sha('profile.json')))
    shutil.copyfile('toolchain.json',md/'toolchain.json')
    for sub in ('llvm','cmake','third-party'):
        for file in (P('src')/sub).rglob('*'):
            if re.match(r'^(license|licence|notice|copying|copyright)(\.|$)',file.name,re.I) and file.is_file() and not file.is_symlink():
                dest=out/'licenses'/file.relative_to('src')
                dest.parent.mkdir(parents=True,exist_ok=True)
                shutil.copyfile(file,dest)
    check((out/'licenses/llvm/LICENSE.TXT').is_file(),'license')
    (out/'qualification-report.md').write_text('# Intel macOS static LLVM\n\nSingle candidate. Verified the ordered archive, Intel object deployment, symbols, force-loaded link and explicit X86 target. Historical empty default retained. Independent consumer qualification required.\n')
    files=sorted(x for x in out.rglob('*') if x.is_file())
    check(sum(x.stat().st_size for x in files)<450*1024**2,'artifact budget')
    (out/'SHA256SUMS').write_text(''.join(sha(x)+'  '+str(x.relative_to(out))+'\n' for x in files))

def tools():
    p=json.loads(P('profile.json').read_text())
    hashes={key:sha(P(os.environ['SDKROOT'])/key if key=='SDKSettings.json' else run('xcrun','--find',key)) for key in p['tools']}
    save('toolchain.json',dict(hashes=hashes,image=os.environ['ImageVersion'],arch=run('uname','-m'),os=run('sw_vers'),xcode=run('xcodebuild','-version'),sdk=run('xcrun','--show-sdk-version'),clang=run('xcrun','clang','--version'),cmake='3.31.10',ninja='1.13.1'))
    check(p['tools']==hashes,[k for k in hashes if hashes[k]!=p['tools'][k]])

def precheck():
    text=P("b/CMakeCache.txt").read_text()
    required=json.loads(P("profile.json").read_text())["cache"]
    required["CMAKE_OSX_SYSROOT"]=os.environ["SDKROOT"]
    for key,value in required.items():
        values=re.findall("^"+key+":[^=]+=([^\n]*)$",text,re.M)
        check(values==[value],(key,value,values))
    pins=json.loads(P('profile.json').read_text())['headers']
    observed={}
    for name in pins:
        if name=='llvm/Support/VCSRevision.h': continue
        path=P('b/include')/name
        if not path.exists(): path=P('src/llvm/include')/name
        observed[name]=sha(path)
    save('header-result.json',observed)
    changed=[k for k in observed if observed[k]!=pins[k]]
    for name in changed:
        if name.startswith('llvm/Config/'):
            print((P('b/include')/name).read_text())
    check(not changed,changed)

def plan():
    targets=[]
    for line in P('missing.txt').read_text().splitlines():
        path=P(line.split('missing: ')[-1])
        check(path.parent.resolve()==P('b/lib').resolve() and re.fullmatch(r'libLLVM\w+\.a',path.name),line)
        targets.append('lib/'+path.name)
    check(targets,'no targets')
    P('targets.txt').write_text('\n'.join(targets))

if __name__=='__main__':
    {'tools':tools,'precheck':precheck,'plan':plan,'package':package}[sys.argv[1]]()
