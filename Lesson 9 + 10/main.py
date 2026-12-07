import json
import os
import threading
import time

import pygame
from bidi.algorithm import get_display
from google import genai
from google.genai import types

from secret_key import API_KEY

# Tried in this order. If one is busy (503) or slow, the next one is used.
MODELS = [
    "gemini-3.6-flash",
    "gemini-3.5-flash",
    "gemini-3.5-flash-lite",      # lighter models, usually less busy
    "gemini-3.1-flash-lite",
    "gemini-flash-lite-latest",
]
QUESTIONS_PER_ROUND = 10
HIGHSCORE_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "highscore.json")

WIDTH, HEIGHT = 900, 650
BG = (30, 34, 48)
PANEL = (45, 50, 70)
WHITE = (240, 240, 240)
GRAY = (150, 155, 170)
YELLOW = (240, 200, 40)
GREEN = (60, 180, 90)
RED = (210, 60, 60)
BLUE = (70, 110, 200)
NEW_GAME_BUTTON = pygame.Rect(WIDTH // 2 - 140, 380, 280, 80)

pygame.init()
screen = pygame.display.set_mode((WIDTH, HEIGHT))
pygame.display.set_caption("טריוויה")
clock = pygame.time.Clock()

FONT_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "PlaypenSansHebrew-VariableFont_wght.ttf")
if not os.path.exists(FONT_PATH):
    FONT_PATH = "/System/Library/Fonts/Supplemental/Arial.ttf"


def load_font(size):
    if os.path.exists(FONT_PATH):
        return pygame.font.Font(FONT_PATH, size)
    return pygame.font.SysFont("arial", size)


font_big = load_font(34)
font = load_font(26)
font_small = load_font(22)

# timeout is in milliseconds, so a stuck request doesn't hang the game forever
client = genai.Client(api_key=API_KEY, http_options=types.HttpOptions(timeout=30000))


# ---------- High score ----------
def load_highscore():
    try:
        with open(HIGHSCORE_FILE, encoding="utf-8") as f:
            return json.load(f).get("highscore", 0)
    except (OSError, ValueError):
        return 0


def save_highscore(value):
    with open(HIGHSCORE_FILE, "w", encoding="utf-8") as f:
        json.dump({"highscore": value}, f)


# ---------- Gemini ----------
def ask_gemini(subject, result):
    """Runs in a thread. Fills result['questions'] or result['error']."""
    prompt = (
        f"צור {QUESTIONS_PER_ROUND} שאלות טריוויה בעברית על הנושא: {subject}.\n"
        "לכל שאלה תן בדיוק 4 תשובות אפשריות, ורק אחת מהן נכונה.\n"
        "השאלות והתשובות קצרות (תשובה עד 5 מילים).\n"
        "correct הוא האינדקס (0-3) של התשובה הנכונה. ערבב את מיקום התשובה הנכונה."
    )
    schema = {
        "type": "array",
        "items": {
            "type": "object",
            "properties": {
                "question": {"type": "string"},
                "answers": {"type": "array", "items": {"type": "string"}},
                "correct": {"type": "integer"},
            },
            "required": ["question", "answers", "correct"],
        },
    }
    try:
        # Try the main model first; if it is busy (503), fall back to the next one
        attempts = MODELS * 2  # go over the whole list twice before giving up
        for i, model in enumerate(attempts):
            try:
                response = client.models.generate_content(
                    model=model,
                    contents=prompt,
                    config=types.GenerateContentConfig(
                        response_mime_type="application/json",
                        response_schema=schema,
                    ),
                )
                print("questions from", model)
                break
            except Exception as e:
                print(model, "failed:", e)
                if i == len(attempts) - 1:
                    raise
                time.sleep(1)
        questions = json.loads(response.text)
        questions = [q for q in questions if len(q["answers"]) == 4 and 0 <= q["correct"] < 4]
        if len(questions) < QUESTIONS_PER_ROUND:
            raise ValueError("לא התקבלו מספיק שאלות")
        result["questions"] = questions[:QUESTIONS_PER_ROUND]
    except Exception as e:
        result["error"] = str(e)


# ---------- Drawing helpers ----------
def heb(text):
    """Turn logical Hebrew text into visual order for pygame."""
    return get_display(text)


def wrap_lines(text, fnt, max_width):
    words = text.split()
    lines, line = [], ""
    for word in words:
        test = (line + " " + word).strip()
        if fnt.size(heb(test))[0] <= max_width:
            line = test
        else:
            if line:
                lines.append(line)
            line = word
    if line:
        lines.append(line)
    return lines


def draw_text(text, fnt, color, x, y, align="right"):
    surf = fnt.render(heb(text), True, color)
    rect = surf.get_rect()
    if align == "right":
        rect.topright = (x, y)
    elif align == "left":
        rect.topleft = (x, y)
    else:
        rect.midtop = (x, y)
    screen.blit(surf, rect)


def draw_wrapped_center(text, fnt, color, rect):
    lines = wrap_lines(text, fnt, rect.width - 20)
    line_h = fnt.get_linesize()
    y = rect.centery - len(lines) * line_h // 2
    for line in lines:
        surf = fnt.render(heb(line), True, color)
        screen.blit(surf, surf.get_rect(midtop=(rect.centerx, y)))
        y += line_h


def answer_rects():
    w, h, gap = 410, 100, 20
    left = (WIDTH - 2 * w - gap) // 2
    top = 400
    rects = []
    # Hebrew reads right to left: answer 0 on the top-right
    for row in range(2):
        for col in range(2):
            x = left + (1 - col) * (w + gap)
            y = top + row * (h + gap)
            rects.append(pygame.Rect(x, y, w, h))
    return rects


def draw_top_bar(topic, points, highscore, q_index, results):
    pygame.draw.rect(screen, PANEL, (0, 0, WIDTH, 120))
    draw_text(f"נושא: {topic}", font, WHITE, WIDTH - 20, 15)
    draw_text(f"נקודות: {points}", font, YELLOW, 20, 15, align="left")
    draw_text(f"שיא אישי: {highscore}", font_small, GRAY, 20, 50, align="left")
    shown = min(q_index + 1, QUESTIONS_PER_ROUND)
    draw_text(f"שאלה {shown} מתוך {QUESTIONS_PER_ROUND}", font_small, GRAY, WIDTH - 20, 50)

    # 5 circles: yellow = not answered, green = right, red = wrong
    r, gap = 13, 38
    start_x = WIDTH // 2 + (QUESTIONS_PER_ROUND - 1) * gap // 2
    for i in range(QUESTIONS_PER_ROUND):
        color = YELLOW
        if i < len(results):
            color = GREEN if results[i] else RED
        cx = start_x - i * gap  # first question on the right
        pygame.draw.circle(screen, color, (cx, 95), r)
        if i == q_index and i >= len(results):
            pygame.draw.circle(screen, WHITE, (cx, 95), r + 4, 2)


# ---------- Game ----------
def main():
    highscore = load_highscore()
    points = 0
    state = "input"  # input / loading / question / answered / error
    subject = ""
    topic = ""
    typed = ""
    message = "הכנס נושא ולחץ Enter"
    questions = []
    q_index = 0
    results = []
    chosen = None
    answered_at = 0
    api_result = {}

    pygame.key.start_text_input()
    running = True
    while running:
        for event in pygame.event.get():
            if event.type == pygame.QUIT:
                running = False

            elif state == "input":
                if event.type == pygame.TEXTINPUT:
                    if len(typed) < 30:
                        typed += event.text
                elif event.type == pygame.KEYDOWN:
                    if event.key == pygame.K_BACKSPACE:
                        typed = typed[:-1]
                    elif event.key in (pygame.K_RETURN, pygame.K_KP_ENTER) and typed.strip():
                        topic = typed.strip()
                        typed = ""
                        api_result = {}
                        threading.Thread(target=ask_gemini, args=(topic, api_result), daemon=True).start()
                        state = "loading"

            elif state == "question" and event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
                for i, rect in enumerate(answer_rects()):
                    if rect.collidepoint(event.pos):
                        chosen = i
                        correct = chosen == questions[q_index]["correct"]
                        results.append(correct)
                        if correct:
                            points += 1
                            if points > highscore:
                                highscore = points
                                save_highscore(highscore)
                        answered_at = pygame.time.get_ticks()
                        state = "answered"
                        break

            elif state == "end":
                clicked = (event.type == pygame.MOUSEBUTTONDOWN and event.button == 1
                           and NEW_GAME_BUTTON.collidepoint(event.pos))
                pressed = event.type == pygame.KEYDOWN and event.key in (pygame.K_RETURN, pygame.K_KP_ENTER)
                if clicked or pressed:
                    message = "הכנס נושא חדש ולחץ Enter"
                    results = []
                    q_index = 0
                    state = "input"

            elif state == "error" and event.type in (pygame.KEYDOWN, pygame.MOUSEBUTTONDOWN):
                message = "הכנס נושא ולחץ Enter"
                state = "input"

        # ----- update -----
        if state == "loading":
            if "questions" in api_result:
                questions = api_result["questions"]
                points = 0  # points reset every round; the high score stays
                q_index = 0
                results = []
                chosen = None
                state = "question"
            elif "error" in api_result:
                message = api_result["error"]
                state = "error"

        if state == "answered" and pygame.time.get_ticks() - answered_at > 1500:
            q_index += 1
            chosen = None
            if q_index >= QUESTIONS_PER_ROUND:
                state = "end"
            else:
                state = "question"

        # ----- draw -----
        screen.fill(BG)
        draw_top_bar(topic or "-", points, highscore, q_index, results)

        if state == "input":
            draw_text(message, font, WHITE, WIDTH // 2, 220, align="center")
            box = pygame.Rect(200, 290, 500, 60)
            pygame.draw.rect(screen, WHITE, box, border_radius=10)
            pygame.draw.rect(screen, BLUE, box, 3, border_radius=10)
            cursor = "|" if pygame.time.get_ticks() // 500 % 2 == 0 else ""
            surf = font.render(heb(typed) + cursor, True, BG)
            screen.blit(surf, surf.get_rect(midright=(box.right - 15, box.centery)))

        elif state == "loading":
            dots = "." * (pygame.time.get_ticks() // 400 % 4)
            draw_text(f"מייצר שאלות על {topic}{dots}", font_big, WHITE, WIDTH // 2, 300, align="center")

        elif state == "end":
            right = sum(results)
            draw_text("סוף המשחק!", font_big, WHITE, WIDTH // 2, 190, align="center")
            draw_text(f"ענית נכון על {right} מתוך {QUESTIONS_PER_ROUND} שאלות", font, WHITE,
                      WIDTH // 2, 250, align="center")
            draw_text(f"סך הנקודות: {points}   |   שיא אישי: {highscore}", font, YELLOW,
                      WIDTH // 2, 300, align="center")
            hover = NEW_GAME_BUTTON.collidepoint(pygame.mouse.get_pos())
            pygame.draw.rect(screen, (80, 200, 110) if hover else GREEN, NEW_GAME_BUTTON, border_radius=15)
            draw_wrapped_center("משחק חדש", font_big, WHITE, NEW_GAME_BUTTON)

        elif state == "error":
            draw_text("שגיאה בקבלת שאלות", font_big, RED, WIDTH // 2, 220, align="center")
            draw_wrapped_center(message, font_small, GRAY, pygame.Rect(100, 270, 700, 150))
            draw_text("לחץ על מקש כלשהו כדי לנסות שוב", font, WHITE, WIDTH // 2, 450, align="center")

        elif state in ("question", "answered"):
            q = questions[q_index]
            q_rect = pygame.Rect(40, 145, WIDTH - 80, 230)
            pygame.draw.rect(screen, PANEL, q_rect, border_radius=15)
            draw_wrapped_center(q["question"], font_big, WHITE, q_rect)

            mouse = pygame.mouse.get_pos()
            for i, rect in enumerate(answer_rects()):
                color = BLUE
                if state == "answered":
                    if i == q["correct"]:
                        color = GREEN
                    elif i == chosen:
                        color = RED
                elif rect.collidepoint(mouse):
                    color = (95, 135, 225)
                pygame.draw.rect(screen, color, rect, border_radius=12)
                draw_wrapped_center(q["answers"][i], font, WHITE, rect)

        pygame.display.flip()
        clock.tick(60)

    pygame.quit()


if __name__ == "__main__":
    main()
