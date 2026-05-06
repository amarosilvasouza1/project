import sys, os, base64, time
from playwright.sync_api import sync_playwright

SESSION_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "whatsapp_session")

def run():
    # we need SOME audio. Let's just generate a small beep using math?
    # Or expect one argument
    audio_path = sys.argv[1]

    with sync_playwright() as p:
        browser = p.chromium.launch_persistent_context(
            user_data_dir=SESSION_DIR,
            headless=False,
            args=["--no-sandbox", "--disable-setuid-sandbox", "--use-fake-ui-for-media-stream"]
        )
        page = browser.pages[0] if browser.pages else browser.new_page()
        page.goto("https://web.whatsapp.com")
        
        print("Wait for chat loaded...")
        try:
            page.wait_for_selector('div#pane-side', timeout=15000)
            print("Side pane loaded.")
        except:
            print("Timeout reading side pane.")
            pass
            
        print("Please click a chat quickly!")
        time.sleep(5)
        
        with open(audio_path, "rb") as f:
            audio_b64 = base64.b64encode(f.read()).decode("utf-8")
            
        duration = page.evaluate(f"""
            async () => {{
                try {{
                    const response = await fetch('data:audio/wav;base64,{audio_b64}');
                    const arrayBuffer = await response.arrayBuffer();
                    const audioContext = new (window.AudioContext || window.webkitAudioContext)();
                    const audioBuffer = await audioContext.decodeAudioData(arrayBuffer);
                    const dest = audioContext.createMediaStreamDestination();
                    const source = audioContext.createBufferSource();
                    source.buffer = audioBuffer;
                    source.connect(dest);
                    const stream = dest.stream;
                    
                    if (!window.originalGetUserMedia) {{
                        window.originalGetUserMedia = navigator.mediaDevices.getUserMedia.bind(navigator.mediaDevices);
                        navigator.mediaDevices.getUserMedia = async (constraints) => {{
                            if (constraints.audio && window.fakeAudioStream) {{
                                return window.fakeAudioStream;
                            }}
                            return window.originalGetUserMedia(constraints);
                        }};
                    }}
                    window.fakeAudioStream = stream;
                    window.fakeAudioSource = source;
                    return audioBuffer.duration;
                }} catch (e) {{
                    return -1;
                }}
            }}
        """)
        
        print(f"Loaded fake audio. Duration: {duration}")
        if duration == -1:
            print("Failed setting up audio.")
            return

        time.sleep(1)
        
        mic_btn = page.locator('[data-icon="ptt"], [data-testid="ptt"]')
        if mic_btn.count() > 0:
            mic_btn.first.click()
            print("Clicked mic.")
            time.sleep(0.5)
            # Start playing fake stream
            page.evaluate("window.fakeAudioSource.start(0);")
            
            wait_time = float(duration) + 0.5
            print(f"Waiting for recording to finish: {wait_time} s")
            time.sleep(wait_time)
            
            send_btn = page.locator('[data-icon="round-send-inv"], [data-testid="ptt-send"], button[aria-label*="Enviar"]')
            if send_btn.count() > 0:
                send_btn.first.click()
                print("Sent audio!")
            else:
                print("Send button not found.")
        else:
            print("Mic button not found.")
        
        time.sleep(3)

if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("Usage: python test_wa_audio.py <audio.wav>")
        sys.exit(1)
    run()
