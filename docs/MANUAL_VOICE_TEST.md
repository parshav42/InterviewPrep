# Manual browser voice verification

Use this checklist in Chrome and Brave with a working camera and microphone.

1. Open the deployed HTTPS site or start the backend locally and open `http://127.0.0.1:8002/`.
2. Sign in and confirm the dashboard appears. If the site requires verification, use the link sent to your email first.
3. Upload a real text-bearing PDF resume. Expected: `Resume analyzed` and `Resume detected` appear.
4. Choose a role and interview settings, then enter the interview. Expected: a real question appears.
5. Allow camera and microphone permissions. Expected: camera preview and both permissions are active.
6. Confirm Satish gives the time-of-day greeting and asks you to introduce yourself. If browser autoplay blocks audio, select **Repeat question**.
7. Wait quietly before answering. The room should keep the question open. Speak a clear answer, then pause for about two seconds.
8. Confirm the transcript updates while you speak and the answer submits automatically after the pause. Give a concrete example and listen for the next question to build on your answer.
9. End the interview. Expected: final feedback and score render.
10. Repeat with camera permission denied. Expected: camera fallback is shown and the interview continues.
11. Repeat with microphone permission denied. Expected: microphone error and text input fallback appear.
12. Repeat in a browser without speech recognition. Confirm the server transcript updates while you speak. If final transcription times out after words appeared, select **Type answer** and confirm those words are in the editable draft. Check that coding questions provide a code field.

If any step fails, inspect the browser console for permission errors, confirm the site is a secure context, confirm the selected microphone/camera is available, and verify `/health` and `/health/llm`. If speech is unavailable, use the text fallback; if permissions are denied, grant them and retry the interview.
