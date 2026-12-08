# Manual browser voice verification

Use this checklist in Chrome and Brave with a working camera and microphone.

1. Open the deployed HTTPS site or start the backend locally and open `http://127.0.0.1:8002/`.
2. Register, enter the verification token, and confirm the dashboard appears.
3. Upload a real text-bearing PDF resume. Expected: `Resume analyzed` and `Resume detected` appear.
4. Choose a role and interview settings, then enter the interview. Expected: a real question appears.
5. Allow camera and microphone permissions. Expected: camera preview and both permissions are active.
6. Confirm the question is spoken aloud. If browser autoplay blocks it, select **Repeat question**.
7. Speak a clear answer. In browser recognition mode, the transcript appears as you speak. In recorded mode, select **Submit answer** after speaking to send the audio for transcription.
8. Confirm the next question appears. With browser speech recognition, you can also stop speaking for about three seconds to submit automatically.
9. End the interview. Expected: final feedback and score render.
10. Repeat with camera permission denied. Expected: camera fallback is shown and the interview continues.
11. Repeat with microphone permission denied. Expected: microphone error and text input fallback appear.
12. Repeat in a browser without speech recognition and allow microphone access. Confirm it records your answer and moves to the next question after submitting. Select **Type answer** to switch to typing.

If any step fails, inspect the browser console for permission errors, confirm the site is a secure context, confirm the selected microphone/camera is available, and verify `/health` and `/health/llm`. If speech is unavailable, use the text fallback; if permissions are denied, grant them and retry the interview.
