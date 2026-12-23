"""Independent Intel archive check. Reads an attested, pinned ZIP only."""
import hashlib, json, os, pathlib, re, stat, subprocess, zipfile
P=pathlib.Path
def need(ok,reason):
    if not ok: raise ValueError(reason)
def digest(f):
    h=hashlib.sha256()
    for chunk in iter(lambda:f.read(1024*1024),b''): h.update(chunk)
    return h.hexdigest()
def execute(*args):
    return subprocess.check_output(args,text=True).strip()

pins=json.loads(P('profile.json').read_text())
source=os.environ['PRODUCER']
artifact=P(os.environ['ARCHIVE'])
with artifact.open('rb') as stream:
    need(digest(stream)==os.environ['ZIP_HASH'],'archive digest')
with zipfile.ZipFile(artifact) as z:
    files={}
    total=0
    unique=set()
    for item in z.infolist():
        name=item.filename
        need(name.isascii() and len(name)<512 and name.lower() not in unique and len(unique)<10000,'name')
        unique.add(name.lower())
        need(not re.search(r'[:\\\x00-\x1f]',name) and all(n not in ('','.','..') for n in name.rstrip('/').split('/')),'path')
        if item.is_dir():continue
        mode=item.external_attr>>16
        need(stat.S_IFMT(mode) in (0,stat.S_IFREG) and not mode&0o111,'mode')
        total+=item.file_size
        need(total<451*2**20,'uncompressed budget')
        with z.open(item) as f:files[name]=digest(f)
    files.pop('SHA256SUMS')
    need(sorted(z.read('SHA256SUMS').decode().splitlines())==sorted(h+'  '+n for n,h in files.items()),'inventory')
    def metadata(name):
        entry='metadata/'+name+'.json'
        need(z.getinfo(entry).file_size<12*2**20,'metadata size')
        return json.loads(z.read(entry))
    src=metadata('provenance')
    need(src==dict(run=os.environ['SOURCE_RUN'],workflow=source,attempt='1',repository=os.environ['GITHUB_REPOSITORY'],profile=hashlib.sha256(P('profile.json').read_bytes()).hexdigest(),tree=pins['tree'],revision=pins['revision']),'source')
    tools=metadata('toolchain')
    need(tools['hashes']==pins['tools'] and tools['arch']=='x86_64' and tools['sdk']=='26.5' and tools['cmake']=='3.31.10' and tools['ninja']=='1.13.1','tool tuple')
    cfg=metadata('build-config')
    need(cfg['profile']==pins['target'] and cfg['version']==pins['version'] and all(cfg['cache'][k]==v for k,v in pins['cache'].items()),'cache')
    libraries=metadata('system-libraries')
    need(len(set(libraries))==len(libraries) and set(libraries)=={'m','z','xml2','edit','System','c++'},libraries)
    need(metadata('abi-report')['headers']==pins['headers'],'headers')
    need('licenses/llvm/LICENSE.TXT' in files,'license')
    for name,h in pins['headers'].items():
        key='include/qualified-generated-headers/'+name
        need(files[key]==h,key)
        dest=P('include')/name
        dest.parent.mkdir(exist_ok=True,parents=True)
        with dest.open('xb') as f:f.write(z.read(key))
    report=metadata('symbols')
    need(files['lib/libLLVM.a']==report['archive'],'archive')
    with z.open('lib/libLLVM.a') as f,P('libLLVM.a').open('xb') as out:
        for chunk in iter(lambda:f.read(1048576),b''):out.write(chunk)
need(execute('xcrun','lipo','-archs','libLLVM.a')=='x86_64','architecture')
names=execute('xcrun','ar','-t','libLLVM.a').splitlines()
names=[x for x in names if x not in ("__.SYMDEF","__.SYMDEF SORTED","__.SYMDEF_64","__.SYMDEF_64 SORTED")]
need(names==[row[0] for row in report['members']],'member order')
with P('libLLVM.a').open('rb') as f:
    need(f.read(8)==b'!<arch>\n','ar')
    hashes=[]
    while header:=f.read(60):
        need(len(header)==60 and header.endswith(bytes([96,10])),'member header')
        size=int(header[48:58])
        payload=f.read(size)
        if size%2:f.read(1)
        if header.startswith(b'#1/'):
            offset=int(header[3:16])
            name=payload[:offset].strip(b'\0')
            payload=payload[offset:]
        else:name=header[:16].strip()
        if not name.startswith(b'__.SYMDEF'):hashes.append(hashlib.sha256(payload).hexdigest())
need(hashes==[row[1] for row in report['members']],'member hashes')
symbols=set(execute('xcrun','nm','-gUj','libLLVM.a').splitlines())
need(len(set(pins['symbols']))==170 and set(pins['symbols'])<=symbols,'exports')
print('Verified input',src,'archive',report['archive'],'members',len(names),'headers',len(pins['headers']),'symbols',len(pins['symbols']),'libraries',libraries,flush=True)
execute('xcrun','clang','-arch','x86_64','-mmacosx-version-min=11.0','-Iinclude','-c','smoke.c','-o','test.o')
execute('xcrun','clang++','-arch','x86_64','-mmacosx-version-min=11.0','test.o',*['-Wl,-u,'+s for s in pins['symbols']],'libLLVM.a',*['-l'+name for name in libraries],'-Wl,-map,smoke.map','-o','smoke')
mapping=P('smoke.map').read_bytes()
objects=mapping.split(b'# Sections:',1)[0].splitlines()
selected=[line for line in objects if b'libLLVM.a' in line]
print('Link map',hashlib.sha256(mapping).hexdigest(),'selected',len(selected),selected[:2],flush=True)
need(selected and b'libLLVM.dylib' not in mapping and 'libLLVM' not in execute('otool','-L','smoke'),'link')
need(set(pins['symbols'])<=set(execute('nm','-Uj','smoke').splitlines()),'linked symbols')
need(not re.search(r'\b_LLVM\w+',execute('nm','-u','smoke')),'undefined imports')
print(execute('otool','-L','smoke'))
a=execute('./smoke')
need(a==execute('./smoke'),'independent process comparison')
print(a)
