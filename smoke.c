#include <llvm-c/Core.h>
#include <llvm-c/ExecutionEngine.h>
#include <stdint.h>
#include <stdio.h>
int main(void) {
    LLVMInitializeAllTargetInfos();
    LLVMInitializeAllTargets();
    LLVMInitializeAllTargetMCs();
    LLVMInitializeAllAsmPrinters();
    LLVMInitializeAllAsmParsers();
    LLVMLinkInMCJIT();
    const char *cpu = "x86_64-apple-macosx11.0.0";
    LLVMTargetRef target = NULL;
    char *error = NULL;
    char *host = LLVMGetDefaultTargetTriple();
    if (!host || *host || !LLVMGetTargetFromTriple(host, &target, &error)) return 1;
    LLVMDisposeMessage(host);
    if (error) LLVMDisposeMessage(error);
    error = NULL;
    if (LLVMGetTargetFromTriple(cpu, &target, &error)) return 2;
    LLVMModuleRef mod = LLVMModuleCreateWithName("arithmetic");
    LLVMSetTarget(mod, cpu);
    LLVMTypeRef ty = LLVMInt32Type();
    LLVMTypeRef args[] = {ty, ty};
    LLVMValueRef sum = LLVMAddFunction(mod, "add_two_values", LLVMFunctionType(ty,args,2,0));
    LLVMBuilderRef builder = LLVMCreateBuilder();
    LLVMPositionBuilderAtEnd(builder, LLVMAppendBasicBlock(sum, "sum"));
    LLVMBuildRet(builder, LLVMBuildAdd(builder,LLVMGetParam(sum,0),LLVMGetParam(sum,1),"result"));
    LLVMDisposeBuilder(builder);
    LLVMTargetMachineRef tm = LLVMCreateTargetMachine(target,cpu,"generic","",LLVMCodeGenLevelDefault,LLVMRelocDefault,LLVMCodeModelDefault);
    LLVMMemoryBufferRef object = NULL;
    if (!tm || LLVMTargetMachineEmitToMemoryBuffer(tm,mod,LLVMObjectFile,&error,&object)) return 3;
    if (LLVMGetBufferSize(object) < 32) return 4;
    const unsigned char *data = (const unsigned char*)LLVMGetBufferStart(object);
    if (data[0]!=0xcf || data[1]!=0xfa || data[2]!=0xed || data[3]!=0xfe || data[4]!=7 || data[7]!=1) return 5;
    printf("X86 object bytes %zu\n", LLVMGetBufferSize(object));
    LLVMDisposeMemoryBuffer(object);
    LLVMDisposeTargetMachine(tm);
    LLVMExecutionEngineRef engine = NULL;
    if (LLVMCreateExecutionEngineForModule(&engine,mod,&error)) return 6;
    uintptr_t address = LLVMGetFunctionAddress(engine,"add_two_values");
    if (!address) return 7;
    int result = ((int (*)(int,int))address)(13,29);
    LLVMDisposeExecutionEngine(engine);
    printf("Explicit X86 MCJIT result %d\n",result);
    return result==42 ? 0 : 8;
}
