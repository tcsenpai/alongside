"""Spike: read Now Playing on macOS via private MediaRemote.framework (pyobjc)."""
import objc, dispatch
from Foundation import NSBundle, NSRunLoop, NSDate

b = NSBundle.bundleWithPath_("/System/Library/PrivateFrameworks/MediaRemote.framework")
print("framework loaded:", b.load())
g = {}
meta = {"arguments": {1: {"callable": {"retval": {"type": b"v"}, "arguments": {0: {"type": b"^v"}, 1: {"type": b"@"}}}}}}
objc.loadBundleFunctions(b, g, [("MRMediaRemoteGetNowPlayingInfo", b"v@@?", "", meta)])
fn = g["MRMediaRemoteGetNowPlayingInfo"]
res = []
def cb(info):
    res.append(dict(info) if info else None)
fn(dispatch.dispatch_get_main_queue(), cb)
end = NSDate.dateWithTimeIntervalSinceNow_(3)
while not res and NSDate.date().compare_(end) < 0:
    NSRunLoop.currentRunLoop().runUntilDate_(NSDate.dateWithTimeIntervalSinceNow_(0.1))
print("result:", res)
