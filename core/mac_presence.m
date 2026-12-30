// Local metadata only. No accessibility permissions. Only names and mode bits leave this process.
#import <Foundation/Foundation.h>
#import <CoreGraphics/CoreGraphics.h>
#import <ApplicationServices/ApplicationServices.h>
#include <sys/sysctl.h>
#include <libproc.h>
#include <unistd.h>

static NSSet *known(void) {
    static NSSet *names;
    static dispatch_once_t once;
    dispatch_once(&once, ^{
        names = [NSSet setWithArray:@[@"codex", @"opencode", @"opencode-cli", @"zcode", @"zcode-cli",
            @"agy", @"codebuddy", @"dsh", @"cursor-agent", @"doubao", @"doubao-cli", @"qwen", @"kimi",
            @"gemini", @"node", @"bun", @"python", @"python3", @"electron", @"agent", @"cursor",
            @"chatgpt", @"antigravity", @"deepseek harness", @"doubaowork", @"workbuddy", @"codebuddy cn", @"doubao 2", @"qwen code"]];
    });
    return names;
}

// Check only a script entry point and fixed mode flags. Never serialize argument strings.
static NSString *entry(int pid, NSString *name, BOOL *busy) {
    BOOL wrapper=[@[@"node",@"bun",@"python",@"python3"] containsObject:name] || [name hasPrefix:@"python3."];
    if (!wrapper && ![known() containsObject:name]) return name;
    int mib[] = {CTL_KERN, KERN_PROCARGS2, pid};
    char buf[65536]; size_t n=sizeof(buf);
    if (sysctl(mib,3,buf,&n,NULL,0) || n<=sizeof(int)) return name;
    int argc=0; memcpy(&argc,buf,sizeof(int));
    char *cur=buf+sizeof(int), *end=buf+n;
    cur+=strnlen(cur,end-cur);
    while(cur<end && !*cur) cur++;
    int start=wrapper?2:1;
    BOOL sessions=NO;
    for(int i=0;i<argc && i<start+5 && cur<end;i++){
        size_t len=strnlen(cur,end-cur);
        if(cur+len==end) break;
        if(i==0 && wrapper && (!strcmp(cur,"zcode-cli") || !strcmp(cur,"zcode"))){
            name=@"zcode-cli";
            wrapper=NO;
            start=1;
        } else if(i==1 && wrapper){
            if(cur[0]=='-') return @"";
            NSString *s=[[NSString stringWithUTF8String:cur] lowercaseString];
            if(!s) break;
            NSString *match=nil;
            for(NSString *agent in @[@"codex",@"opencode",@"zcode",@"codebuddy",@"doubao",@"qwen",@"kimi",@"dsh",@"cursor-agent",@"agy",@"opencode-ai",@"codebuddy-code",@"qwen-code",@"doubao-cli",@"kimi-cli",@"gemini"]) {
                if([[[s lastPathComponent] stringByDeletingPathExtension] isEqual:agent] ||
                   [s containsString:[NSString stringWithFormat:@"/%@/",agent]] ||
                   [s containsString:[NSString stringWithFormat:@"/%@-cli/",agent]]){match=agent;break;}
            }
            if(!match) return @"";
            NSDictionary *aliases=@{@"opencode-ai":@"opencode",@"codebuddy-code":@"codebuddy",
                                    @"qwen-code":@"qwen",@"doubao-cli":@"doubao",@"kimi-cli":@"kimi"};
            name=aliases[match] ?: match;
        } else if (i>=start){
            if (!strcmp(cur,"--help") || !strcmp(cur,"--version") || !strcmp(cur,"-h") || !strcmp(cur,"serve") ||
                !strcmp(cur,"app-server") || !strcmp(cur,"mcp") || !strcmp(cur,"models") || !strcmp(cur,"login")) return @"";
            if (!strcmp(cur,"sessions") && ([name isEqual:@"doubao"] || [name isEqual:@"doubao-cli"])) {
                sessions=YES;
            } else if (([name isEqual:@"codex"] && !strcmp(cur,"exec")) ||
                ([name isEqual:@"opencode"] && !strcmp(cur,"run")) ||
                ([name isEqual:@"dsh"] && (!strcmp(cur,"headless") || !strcmp(cur,"--profile=headless"))) ||
                (([name isEqual:@"doubao"] || [name isEqual:@"doubao-cli"]) &&
                    (!strcmp(cur,"wait") || !strcmp(cur,"submit") || (sessions && (!strcmp(cur,"send") || !strcmp(cur,"create"))))) ||
                !strcmp(cur,"--print") || !strcmp(cur,"--prompt") ||
                (!strcmp(cur,"-p") && ![name isEqual:@"codex"] && ![name isEqual:@"opencode"])){
                *busy=YES;
                break;
            }
            if (*cur!='-' && strcmp(cur,"sessions") && strcmp(cur,"headless") && strcmp(cur,"turns") && strcmp(cur,"runs")) break;
        }
        cur+=len+1;
    }
    return name;
}

int ab_processes(char *buffer, size_t capacity) {
    @autoreleasepool {
        int mib[]={CTL_KERN,KERN_PROC,KERN_PROC_UID,(int)getuid()};
        size_t n=0;
        if (sysctl(mib,4,NULL,&n,NULL,0)) return -1;
        n+=sizeof(struct kinfo_proc)*64;
        struct kinfo_proc *list=calloc(1,n);
        if(!list) return -1;
        if(sysctl(mib,4,list,&n,NULL,0)){free(list);return -1;}
        NSMutableArray *rows=[NSMutableArray array];
        for(size_t i=0;i<n/sizeof(*list);i++){
            struct kinfo_proc *p=&list[i];
            const int pid=p->kp_proc.p_pid;
            if (pid<=0 || p->kp_proc.p_stat==SZOMB) continue;
            NSString *name=[[NSString stringWithUTF8String:p->kp_proc.p_comm] lowercaseString];
            if(!name) continue;
            BOOL tty=p->kp_eproc.e_tdev!=NODEV && p->kp_eproc.e_tpgid>0 && p->kp_eproc.e_tpgid==p->kp_eproc.e_pgid;
            NSString *path=@""; BOOL busy=NO;
            if([known() containsObject:name] || [name hasPrefix:@"deepseek har"] || [name hasPrefix:@"python3."]){
                char exe[PROC_PIDPATHINFO_MAXSIZE]={0};
                if(proc_pidpath(pid,exe,sizeof(exe))>0) path=[NSString stringWithUTF8String:exe] ?: @"";
                if(tty && name.length) name=entry(pid,name,&busy);
            } else name=@"";
            if(!name.length) { path=@""; }
            [rows addObject:@[@(pid),@(p->kp_eproc.e_ppid),@(tty),name,path,@(busy)]];
        }
        free(list);
        NSData *data=[NSJSONSerialization dataWithJSONObject:rows options:0 error:nil];
        if(!data || data.length>=capacity) return -1;
        memcpy(buffer,data.bytes,data.length);
        return (int)data.length;
    }
}

// Opt-in local attention. Never inspect a window title, document, key or clipboard.
// NSRunningApplication registers the headless Python worker as a foreground
// app and leaves its icon bouncing in the Dock. Read the current process
// directly, without initializing AppKit or relying on a Cocoa event loop.
static NSDictionary *foregroundInfo(void) {
    ProcessSerialNumber psn = {0,0};
#pragma clang diagnostic push
#pragma clang diagnostic ignored "-Wdeprecated-declarations"
    if (GetFrontProcess(&psn) != noErr) return nil;
    return CFBridgingRelease(ProcessInformationCopyDictionary(&psn, kProcessDictionaryIncludeAllInformationMask));
#pragma clang diagnostic pop
}

// A new symbol prevents an old dylib silently serving stale samples after an update.
int ab_foreground_v2(char *buffer, size_t capacity) {
    @autoreleasepool {
        // Do not leave a foreground conference running through display sleep.
        if (CGDisplayIsAsleep(CGMainDisplayID())) {
            static const char asleep[] = "[\"loginwindow\",\"com.apple.loginwindow\",0]";
            if (sizeof(asleep) > capacity) return -1;
            memcpy(buffer, asleep, sizeof(asleep));
            return (int)sizeof(asleep)-1;
        }
        NSDictionary *info = foregroundInfo();
        NSString *name = info[@"CFBundleName"] ?: info[@"CFBundleExecutable"];
        NSString *bundle = info[@"CFBundleIdentifier"];
        if (!name.length && !bundle.length) return -1;
        double idle=CGEventSourceSecondsSinceLastEventType(kCGEventSourceStateCombinedSessionState,kCGAnyInputEventType);
        NSData *data=[NSJSONSerialization dataWithJSONObject:@[name ?: @"", bundle ?: @"", @(idle)] options:0 error:nil];
        if(!data || data.length>=capacity) return -1;
        memcpy(buffer,data.bytes,data.length);
        return (int)data.length;
    }
}
