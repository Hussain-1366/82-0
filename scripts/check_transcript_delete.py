import json
with open('C:\\Users\\hussa\\.gemini\\antigravity-ide\\brain\\0c6d258d-b1d5-4660-8169-708f9719eb40\\.system_generated\\logs\\transcript.jsonl', 'r', encoding='utf-8') as f:
    for line in f:
        if 'DELETE FROM' in line:
            print(line[:200])
