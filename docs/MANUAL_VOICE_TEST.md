# Manual browser voice verification

Use this checklist in Chrome and Brave with a working camera and microphone.

1. Configure Whisper and check that `/health/voice` reports Groq and the expected model. Open the deployed HTTPS site or start the backend locally and open `http://127.0.0.1:8002/`. [Voice setup](../DEPLOYMENT.md#voice-path)
2. Sign in and confirm the dashboard appears. If the site requires verification, use the link sent to your email first.
3. Upload a real text-bearing PDF resume. Expected: `Resume analyzed` and `Resume detected` appear.
4. Choose a role and interview settings, then enter the interview. Expected: a real question appears.
5. Allow camera and microphone permissions. Expected: camera preview and both permissions are active.
6. Confirm Satish gives the time-of-day greeting and asks you to introduce yourself. If browser autoplay blocks audio, select **Repeat question**.
7. Wait quietly before answering. Speak two sentences with a pause between them, then wait for the full answer to finish transcribing. Repeat with **Submit answer** to finish on demand. Check that interviewer playback stays out of the recorded answer.
8. Check that a preview can update during speech and the next question only follows the completed Whisper transcript. Try Indian English at a fast and slow pace, Hindi mixed with English technical terms, repeated words, and a longer answer.
9. End the interview. Expected: final feedback and score render.
10. Repeat with camera permission denied. Expected: camera fallback is shown and the interview continues.
11. Repeat with microphone permission denied. Expected: microphone error and text input fallback appear.
12. Interrupt the network or disconnect the microphone while recording an answer. Confirm the app offers **Retry answer** for the saved recording or **Edit transcript** for the draft. Check that failed or uncertain recognition keeps the current question open. Check that coding questions provide a code field.

If any step fails, check device permissions, `/health/voice`, and the browser's recording diagnostics. The backend logs decode and Whisper latency separately from interview LLM usage.

## Compare Whisper models locally

Use a JSON array of clips with `path` relative to the manifest, `reference`, an optional `language` of `en` or `hi`, an optional `category`, and optional technical vocabulary in `context`. For the included Indian-English sample, run this command from `backend/` with `GROQ_API_KEY` set in `.env` or the environment:

```bash
.venv/bin/python -m scripts.benchmark_whisper tests/fixtures/voice/manifest.json
```

The benchmark sends each clip to both Groq models and measures normalized word error rate, median and 95th-percentile transcription latency, and failed requests. Extend the manifest with recordings you have permission to send to Groq.

### Local benchmark results

The run used 19 identical inputs for each model. The set included 11 licensed Indian-English lecture clips, four controlled technical clips, a synthetic Hindi–English clip, and three stress clips for background noise, a pause with repeated words, and a 145-second answer. Both models returned transcripts for 16 of the same inputs. The table compares WER only on matching successful inputs. [NPTEL2020 samples](https://github.com/AI4Bharat/NPTEL2020-Indian-English-Speech-Dataset) · [Additional Indian-English clips](https://huggingface.co/datasets/auraCodes/indian-english-hindi-tts-60min)

| Measure | Whisper Large v3 | Whisper Large v3 Turbo |
| --- | ---: | ---: |
| Paired WER, all 16 matched clips | 5.62% | 4.06% |
| Paired WER, eight clean Indian-English clips | 16.39% | 9.29% |
| WER, four controlled technical clips | 0.00% | 4.17% |
| WER, one synthetic Hindi–English clip | 38.46% | 53.85% |
| Paired STT latency, median / 95th percentile | 3.45 s / 9.96 s | 2.86 s / 34.26 s |
| STT timeouts across all 19 inputs | 2 | 3 |
| STT time on the 145-second clip | 9.96 s | 34.26 s |

The 5% target remains unmet on the clean Indian-English subset. The overall rate is weighted by reference word count, so the 372-word long answer has a substantial effect. Median local decode time was 51 ms. STT timings include network, encoding, and any retry time. Interview LLM and TTS timings are outside this benchmark. The pause regression uses licensed speech played into Chromium. The hardware checklist covers microphones, speakers, and browsers outside that setup.

A separate smoke test through the local HTTP routes measured 2.43 seconds for live Whisper transcription, 32 milliseconds to save the answer and return the next question using the mock interview model, and 54 milliseconds to synthesize the next question with local eSpeak. These are single-run timings.
