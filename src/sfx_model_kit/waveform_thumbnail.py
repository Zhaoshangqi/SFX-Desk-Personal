from .waveform_preview import waveform_preview


MAX_THUMBNAIL_PEAKS = 96


def waveform_thumbnail(service, file_id):
    if type(file_id) is not int or not 1 <= file_id <= 9_007_199_254_740_991:
        raise ValueError("file_id must be a positive safe integer")
    waveform = waveform_preview(service, file_id, allow_fallback=False)
    peaks = waveform["peaks"]
    count = min(MAX_THUMBNAIL_PEAKS, len(peaks))
    pooled = [max(peaks[index * len(peaks) // count:(index + 1) * len(peaks) // count])
              for index in range(count)]
    return {"fileId": file_id, "sourceIdentity": waveform["sourceIdentity"], "peaks": pooled,
            "duration": waveform["duration"], "sampleRate": waveform["sampleRate"],
            "channels": waveform["channels"]}
