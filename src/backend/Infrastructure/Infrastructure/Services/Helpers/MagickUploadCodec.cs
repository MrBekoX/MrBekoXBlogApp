using ImageMagick;
using static BlogApp.Infrastructure.Services.Helpers.ImageProcessingSecurity;

namespace BlogApp.Infrastructure.Services.Helpers;

internal static class MagickUploadCodec
{
    internal static async Task<MagickImageCollection> ReadAsync(MemoryStream input, MagickFormat format,
        ContainerInfo container, CancellationToken cancellationToken)
    {
        var images = new MagickImageCollection();
        try
        {
            input.Position = 0;
            await images.ReadAsync(input, format, cancellationToken);
            cancellationToken.ThrowIfCancellationRequested();
            if (images.Count != container.Frames)
                throw InvalidImage("The decoded image does not match its validated container.");
            if ((format == MagickFormat.Gif || format == MagickFormat.WebP && container.Animated)
                && images.Any(frame => frame.Width != container.Width || frame.Height != container.Height || frame.HasAlpha))
            {
                // ImageMagick coalesces offset frames using their native disposal
                // and WebP blend properties. Opaque full-canvas frames need no copy.
                // Its canvas inherits the first frame's alpha trait. Keep an
                // alpha channel for later replacement and background disposal.
                if (format == MagickFormat.WebP && !images[0].HasAlpha)
                    images[0].Alpha(AlphaAction.Set);
                try { images.Coalesce(); }
                catch (MagickCacheErrorException)
                {
                    // Native coalescing retains the entire source sequence until
                    // it has copied every canvas. Consume frames in order instead.
                    using var rawFrames = images;
                    images = CoalesceWithinCache(rawFrames, format, container, cancellationToken);
                }
            }
            ValidateDecodedImage(images, container.Width, container.Height, container.Frames);

            if (container.Animated && container.Durations is { } durations)
            {
                for (var i = 0; i < images.Count; i++)
                {
                    // Preserve the container time base independently of decoder rounding.
                    images[i].AnimationDelay = durations[i];
                    images[i].AnimationTicksPerSecond = 1000;
                    if (format != MagickFormat.Gif)
                        images[i].AnimationIterations = container.RepeatCount;
                }
            }
            return images;
        }
        catch
        {
            images.Dispose();
            throw;
        }
    }

    private static MagickImageCollection CoalesceWithinCache(MagickImageCollection rawFrames, MagickFormat format,
        ContainerInfo container, CancellationToken cancellationToken)
    {
        var result = new MagickImageCollection();
        IMagickImage<ushort>? canvas = null;
        try
        {
            while (rawFrames.Count > 0)
            {
                cancellationToken.ThrowIfCancellationRequested();
                var raw = rawFrames[0];
                rawFrames.RemoveAt(0);
                var retainedByCanvas = false;
                try
                {
                    var width = raw.Width;
                    var height = raw.Height;
                    var page = raw.Page;
                    var disposal = raw.GifDisposeMethod;
                    var delay = raw.AnimationDelay;
                    var ticks = raw.AnimationTicksPerSecond;
                    var iterations = raw.AnimationIterations;
                    var hasNext = rawFrames.Count > 0;
                    var fullCanvas = width == container.Width && height == container.Height;
                    var overlay = format == MagickFormat.WebP
                        ? raw.GetAttribute("webp:mux-blend") == "AtopBackgroundAlphaBlend"
                        : raw.HasAlpha;
                    using var previous = hasNext && disposal == GifDisposeMethod.Previous ? canvas?.Clone() : null;

                    if (fullCanvas)
                    {
                        // An independent full frame is already a canvas. When
                        // blending is required, compose into the unique incoming
                        // frame to avoid copying the previous full-canvas cache.
                        if (overlay && raw.HasAlpha && canvas is { } behind)
                            WithProgress(raw, cancellationToken, () => raw.Composite(behind, CompositeOperator.DstOver));
                        canvas?.Dispose();
                        canvas = raw;
                        retainedByCanvas = true;
                    }
                    else
                    {
                        canvas ??= new MagickImage(MagickColors.Transparent, (uint)container.Width, (uint)container.Height);
                        var target = canvas;
                        WithProgress(target, cancellationToken, () =>
                        {
                            if (!target.HasAlpha)
                                target.Alpha(AlphaAction.Set);
                            target.Composite(raw, page.X, page.Y, overlay ? CompositeOperator.Over : CompositeOperator.Copy);
                        });
                    }

                    var displayed = canvas.Clone();
                    result.Add(displayed);
                    displayed.ResetPage();
                    displayed.AnimationDelay = delay;
                    displayed.AnimationTicksPerSecond = ticks;
                    displayed.AnimationIterations = iterations;
                    // A full displayed GIF frame is cleared before the next
                    // full frame displays any transparent pixels.
                    displayed.GifDisposeMethod = GifDisposeMethod.Background;

                    if (!hasNext)
                        continue;

                    if (disposal == GifDisposeMethod.Previous || disposal == GifDisposeMethod.Background && fullCanvas)
                    {
                        canvas.Dispose();
                        canvas = previous?.Clone();
                    }
                    else if (disposal == GifDisposeMethod.Background)
                    {
                        using var clear = new MagickImage(MagickColors.Transparent, width, height);
                        var target = canvas;
                        WithProgress(target, cancellationToken, () => target.Composite(clear, page.X, page.Y, CompositeOperator.Copy));
                    }
                }
                finally
                {
                    if (!retainedByCanvas)
                        raw.Dispose();
                }
            }
            return result;
        }
        catch
        {
            result.Dispose();
            throw;
        }
        finally
        {
            canvas?.Dispose();
        }
    }

    internal static void PrepareImages(MagickImageCollection images, uint maxWidth, uint maxHeight,
        CancellationToken cancellationToken)
    {
        foreach (var image in images)
        {
            WithProgress(image, cancellationToken, () =>
            {
                image.Strip();
                if (image.Width > maxWidth || image.Height > maxHeight)
                    ResizeWithinCache(image, new MagickGeometry(maxWidth, maxHeight));
                image.ResetPage();
            });
        }
    }

    internal static MagickImageCollection CreateThumbnail(MagickImageCollection images, uint width, uint height,
        bool preserveAnimation, CancellationToken cancellationToken)
    {
        var thumbs = new MagickImageCollection();
        try
        {
            var frameCount = preserveAnimation ? images.Count : 1;
            for (var i = 0; i < frameCount; i++)
            {
                cancellationToken.ThrowIfCancellationRequested();
                var thumbnail = images[i].Clone();
                thumbs.Add(thumbnail);
                WithProgress(thumbnail, cancellationToken, () =>
                {
                    // Crop the source before scaling so narrow images never
                    // allocate a large fill-area intermediate canvas.
                    var cropWidth = Math.Min(thumbnail.Width,
                        (uint)Math.Max(1, ((ulong)thumbnail.Height * width + height / 2u) / height));
                    var cropHeight = Math.Min(thumbnail.Height,
                        (uint)Math.Max(1, ((ulong)thumbnail.Width * height + width / 2u) / width));
                    if (cropWidth != thumbnail.Width || cropHeight != thumbnail.Height)
                    {
                        thumbnail.Crop(cropWidth, cropHeight, Gravity.Center);
                        thumbnail.ResetPage();
                    }
                    ResizeWithinCache(thumbnail, new MagickGeometry(width, height) { IgnoreAspectRatio = true });
                    thumbnail.ResetPage();
                });
            }
            ValidateDecodedImage(thumbs, (int)width, (int)height, frameCount);
            return thumbs;
        }
        catch
        {
            thumbs.Dispose();
            throw;
        }
    }

    private static void ResizeWithinCache(IMagickImage<ushort> image, MagickGeometry geometry)
    {
        try { image.Resize(geometry); }
        catch (MagickCacheErrorException)
        {
            // The separable resizer needs an extra intermediate cache. Adaptive
            // resizing retains the geometry without retaining that intermediate.
            image.AdaptiveResize(geometry);
        }
    }

    internal static async Task WriteStillAsync(IMagickImage<ushort> image, Stream output, MagickFormat format,
        int? webpQuality, CancellationToken cancellationToken)
    {
        if (format == MagickFormat.WebP && webpQuality is { } quality)
        {
            // Zero is the native "use default" sentinel. Use the lowest explicit setting.
            image.Quality = (uint)Math.Max(1, quality);
            image.Settings.SetDefine(MagickFormat.WebP, "alpha-quality", 100);
            image.Settings.SetDefine(MagickFormat.WebP, "low-memory", true);
            image.Settings.SetDefine(MagickFormat.WebP, "thread-level", 0);
            if (quality == 100)
                image.Settings.SetDefine(MagickFormat.WebP, "exact", true);
        }
        if (format == MagickFormat.Png && image.Depth == 16)
        {
            // The explicit RGBA16 encoder avoids the generic PNG encoder's
            // color-type selection and its extra full-canvas cache.
            if (image.HasAlpha)
                format = MagickFormat.Png64;
            else
                image.Settings.SetDefine(MagickFormat.Png, "bit-depth", 16);
        }

        EventHandler<ProgressEventArgs> progress = (_, args) => args.Cancel = cancellationToken.IsCancellationRequested;
        image.Progress += progress;
        try
        {
            cancellationToken.ThrowIfCancellationRequested();
            await image.WriteAsync(output, format, cancellationToken);
            cancellationToken.ThrowIfCancellationRequested();
        }
        catch (MagickException) when (cancellationToken.IsCancellationRequested)
        {
            throw new OperationCanceledException(cancellationToken);
        }
        finally
        {
            image.Progress -= progress;
        }
    }

    private static void WithProgress(IMagickImage<ushort> image, CancellationToken cancellationToken, Action action)
    {
        EventHandler<ProgressEventArgs> progress = (_, args) => args.Cancel = cancellationToken.IsCancellationRequested;
        image.Progress += progress;
        try
        {
            cancellationToken.ThrowIfCancellationRequested();
            action();
            cancellationToken.ThrowIfCancellationRequested();
        }
        catch (MagickException) when (cancellationToken.IsCancellationRequested)
        {
            throw new OperationCanceledException(cancellationToken);
        }
        finally
        {
            image.Progress -= progress;
        }
    }
}
