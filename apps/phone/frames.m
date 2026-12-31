// frames <video> <folder> <longest side> <seconds between, 0 = every frame>: writes f-<milliseconds>.jpg and prints one
// line of JSON: when each frame of the video was shown.
#import <AVFoundation/AVFoundation.h>
#import <CoreImage/CoreImage.h>
#import <ImageIO/ImageIO.h>

int main(int argc, const char **argv) {
    @autoreleasepool {
        if (argc < 5)
            return 2;
        AVURLAsset *asset = [AVURLAsset assetWithURL:[NSURL fileURLWithPath:@(argv[1])]];
        __block AVAssetTrack *track = nil;
        dispatch_semaphore_t loaded = dispatch_semaphore_create(0);
        [asset loadTracksWithMediaType:AVMediaTypeVideo
                     completionHandler:^(NSArray<AVAssetTrack *> *tracks, NSError *error) {
                         track = tracks.firstObject;
                         dispatch_semaphore_signal(loaded);
                     }];
        dispatch_semaphore_wait(loaded, DISPATCH_TIME_FOREVER);
        if (!track)
            return 3;
        AVAssetReader *reader = [AVAssetReader assetReaderWithAsset:asset error:nil];
        AVAssetReaderTrackOutput *out = [AVAssetReaderTrackOutput
            assetReaderTrackOutputWithTrack:track
                             outputSettings:@{
                                 (id)kCVPixelBufferPixelFormatTypeKey : @(kCVPixelFormatType_32BGRA)
                             }];
        [reader addOutput:out];
        [reader startReading];
        CIContext *context = [CIContext contextWithOptions:nil];
        CGColorSpaceRef space = CGColorSpaceCreateDeviceRGB();
        double longest = atof(argv[3]), every = atof(argv[4]), next = -1;
        NSMutableArray *times = [NSMutableArray array];
        CMSampleBufferRef sample;
        while ((sample = [out copyNextSampleBuffer])) {
            @autoreleasepool {
                CVImageBufferRef pixels = CMSampleBufferGetImageBuffer(sample);
                double at = CMTimeGetSeconds(CMSampleBufferGetPresentationTimeStamp(sample));
                if (pixels) {
                    [times addObject:@(round(at * 1000))];
                    if (at >= next) {
                        next = at + every - 0.002;
                        CIImage *image =
                            [[CIImage imageWithCVPixelBuffer:pixels] imageByApplyingTransform:track.preferredTransform];
                        double scale = MIN(1, longest / MAX(image.extent.size.width, image.extent.size.height));
                        image = [image imageByApplyingTransform:CGAffineTransformMakeScale(scale, scale)];
                        NSURL *to =
                            [NSURL fileURLWithPath:[NSString stringWithFormat:@"%s/f-%06.0f.jpg", argv[2], at * 1000]];
                        [context writeJPEGRepresentationOfImage:image
                                                          toURL:to
                                                     colorSpace:space
                                                        options:@{
                                                            (id)kCGImageDestinationLossyCompressionQuality : @0.8
                                                        }
                                                          error:nil];
                    }
                }
                CFRelease(sample);
            }
        }
        NSData *json = [NSJSONSerialization dataWithJSONObject:times options:0 error:nil];
        fwrite(json.bytes, 1, json.length, stdout);
    }
    return 0;
}
