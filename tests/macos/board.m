// Use a private Apple pasteboard, never the system general pasteboard.
#import <AppKit/AppKit.h>
int main(int argc, char **argv) {
    @autoreleasepool {
        NSString *label = NSProcessInfo.processInfo.environment[@"CX_PASTEBOARD"];
        if (![label hasPrefix:@"org.claudexx.fixture."] || label.length != 53) return 2;
        NSCharacterSet *hex = [NSCharacterSet characterSetWithCharactersInString:@"0123456789abcdef"];
        if ([[label substringFromIndex:21] rangeOfCharacterFromSet:hex.invertedSet].location != NSNotFound) return 2;
        NSPasteboard *p = [NSPasteboard pasteboardWithName:label];
        if (!p) return 3;
        NSString *tool = [NSString stringWithUTF8String:argv[0]].lastPathComponent;
        if ([tool isEqualToString:@"pbcopy"] && argc == 1) {
            NSData *d = [[NSFileHandle fileHandleWithStandardInput] readDataToEndOfFile];
            if (d.length > 512) return 4;
            NSString *s = [[NSString alloc] initWithData:d encoding:NSUTF8StringEncoding];
            [p clearContents];
            return s && [p setString:s forType:NSPasteboardTypeString] ? 0 : 5;
        }
        if ([tool isEqualToString:@"pbpaste"] && argc == 3 &&
            !strcmp(argv[1], "-Prefer") && !strcmp(argv[2], "txt")) {
            NSString *s = [p stringForType:NSPasteboardTypeString];
            if (!s) return 6;
            [[NSFileHandle fileHandleWithStandardOutput] writeData:[s dataUsingEncoding:NSUTF8StringEncoding]];
            return 0;
        }
        if ([tool isEqualToString:@"board"] && argc == 2 && !strcmp(argv[1],"release")) {
            [p releaseGlobally];
            return 0;
        }
        return 7;
    }
}
