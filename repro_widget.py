import os
import re
from google import genai
from google.genai import types
from dotenv import load_dotenv
import widget_prompts

load_dotenv()

client = genai.Client(api_key=os.getenv("GOOGLE_API_KEY"))

def parse_widget_response(text: str) -> dict:
    result = {
        "html": "",
        "css": "",
        "js": "",
        "manifest": "",
        "text": ""
    }
    
    # Message block
    message_match = re.search(r"```message\s*([\s\S]*?)\s*```", text, re.IGNORECASE)
    if message_match:
        result["text"] = message_match.group(1).strip()

    def extract_block(lang):
        # Precise regex to avoid matching 'json' when looking for 'js'
        # Matches ```lang followed by whitespace or end of line
        regex = rf"```(?:{lang})(?:\s+|$)([\s\S]*?)\s*```"
        match = re.search(regex, text, re.IGNORECASE)
        return match.group(1).strip() if match else None

    result["html"] = extract_block("html")
    result["css"] = extract_block("css")
    # For JS, we want to be very specific to avoid 'json'
    result["js"] = extract_block("javascript|js")

    return result

def test_clock_gen():
    prompt = "Create an analogue digital clock widget and make it enterprise ready also add some animations in which the clock is working as well should show live time"
    
    system_prompt = widget_prompts.get_system_prompt()
    
    response = client.models.generate_content(
        model='gemini-2.0-flash',
        contents=[f"{system_prompt}\n\nUSER PROMPT: {prompt}"]
    )
    
    print("--- RAW RESPONSE ---")
    print(response.text)
    
    parsed = parse_widget_response(response.text)
    
    print("\n--- PARSED HTML ---")
    print(parsed["html"][:500] + "...")
    
    print("\n--- PARSED JS ---")
    print(parsed["js"])
    
    return parsed

if __name__ == "__main__":
    test_clock_gen()
