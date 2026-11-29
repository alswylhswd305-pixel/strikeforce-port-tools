# SAUD RSX Graphics Recovery v0.1
A diagnostic tool for recovering original PS3 graphics quality in Strikeforce on Windows, with no artificial enhancements.

- Inspect draw commands, shadows, scene depth, and Present operations.
- Compare normalized draw commands between RPCS3 and the converted build.
- Compare images matched by scene and resolution, with an optional crop to isolate the HUD.
- A first-pass distinction between a display-output problem and a problem inside the GPU.

## Trial
Python 3.10+; the image part needs Pillow. The tool does not auto-install anything and does not connect to the network. If Pillow is not installed, ask Claude to install it, or use log inspection only. Run TRY_DEMO.bat to try synthetic logs. Run `python -m unittest -v test_rsx` after Pillow is available to run the tests.

Give Claude or Grok this folder and the INTEGRATION.md guide. Leave the stable copy unchanged. The tool does not automatically know your local engine log format; it must be wired to the logs or to RenderDoc through a JSONL converter as described in the guide. It does not fix the engine by itself and does not guarantee a full match. The tests here are synthetic tests on Linux, not game or Windows tests.
