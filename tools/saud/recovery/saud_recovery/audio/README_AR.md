# SAUD Original Audio Recovery v0.1

A diagnostic tool for recovering the original audio layout, not a ready-made engine fix. The goal is to match the PS3, not to raise quality artificially. It contains no game files, does not connect to the network, and does not modify your engine. Python 3.9+; no extra libraries.

## Usage
1. Extract it into its own folder. Run TRY_DEMO.bat. The tests and sample files are synthetic only.
2. Give Claude or Grok the INTEGRATION.md file and ask them to integrate the tool into a separate working copy.
3. After you have PCM recordings or normalized logs from the same scene and the same playback of the audio clip:

```
python audio_recovery.py trace reference.jsonl native.jsonl
python audio_recovery.py wav reference.wav native.wav
python audio_recovery.py wav reference.wav native.wav --ref-start 0 --native-start 480 --frames 48000
python audio_recovery.py raw-to-wav guest.pcm corrected.wav --rate 48000 --channels 2 --endian big --order 1 0
```

The last command is an example only: do not use 48000, two channels, or a channel swap unless the real source format has been confirmed. It converts interleaved signed 16-bit PCM to WAV and corrects byte and channel order from explicit settings; it does not decode ATRAC and does not reconstruct missing audio. It will not overwrite an existing file.

## Results
- trace: first observed difference on the audio path for each clip instance. Unobserved events may simply be missing from the log.
- wav: level per channel, zero and clipped samples, number of differing samples, first differing frame, RMSE and SNR inside an aligned comparison window. null means not computable, not 0 dB. It does not compare PCM directly if the sample rate or channel count differs.
- exit code 0 means the analysis ran, not that the audio matches. On the test system, read the JSON and check the required criterion.

There is no real game test in this package. Do not upload private game logs or assets to the public repository. Keep the stable copy unchanged. Do not replace voices with generated ones or enhance them before the original is recovered.
