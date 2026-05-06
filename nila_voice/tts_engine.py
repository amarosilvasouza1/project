import os
try:
    from pyttsx3 import speak as pyttsx3_speak
    _ttsx3_available = True
except ImportError:
    _ttsx3_available = False

def speak(text):
    """Fala o texto usando TTS."""
    try:
        if _ttsx3_available:
            engine = pyttsx3_speak
            engine.setProperty('rate', 150)
            voices = engine.getProperty('voices')
            for voice in voices:
                if 'portuguese' in voice.name.lower() or 'brazil' in voice.name.lower() or 'pt' in voice.id.lower():
                    engine.setProperty('voice', voice.id)
                    break
            engine.say(text)
            engine.runAndWait()
    except Exception as e:
        print(f"[TTS] Erro: {e}")