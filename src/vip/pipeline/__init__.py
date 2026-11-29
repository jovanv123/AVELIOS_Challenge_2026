"""The spoken turn pipeline: student audio -> transcript + speech analysis -> patient reply -> TTS.

    speech.py         transcription and structured voice analysis of the student's turn
    patient_reply.py  the patient model call (persona + patient_view only, never examiner_view)
    tts.py            speech synthesis (OpenAI or ElevenLabs)
    turn.py           one full turn, as returned to the browser
    prompts/          system prompts and JSON schemas for the model calls
"""
