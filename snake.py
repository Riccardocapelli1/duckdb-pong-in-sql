"""
DuckSnake - A Snake game implemented entirely in SQL using DuckDB

MIT License
Copyright (c) 2025 Riccardo Capelli
"""

import time, curses, duckdb, random

# =============================================================================
# GAME SETUP - Initialize game parameters and state in SQL
# =============================================================================
SETUP_SQL = """
CREATE TABLE params (W INTEGER, H INTEGER);
INSERT INTO params VALUES (80, 25);

CREATE TABLE state (
  tick INTEGER,
  score INTEGER,
  game_over BOOLEAN,
  vx INTEGER,
  vy INTEGER,
  food_x INTEGER,
  food_y INTEGER,
  len INTEGER
);

CREATE TABLE snake (
  x INTEGER,
  y INTEGER,
  tick INTEGER
);

-- Initial State
INSERT INTO state VALUES (
  5, -- tick
  0, -- score
  false, -- game_over
  1, 0, -- vx, vy (moving right)
  60, 12, -- food
  5 -- len
);

-- Initial Snake (5 segments, head at 10,12)
INSERT INTO snake 
SELECT 10 - i, 12, 5 - i 
FROM range(5) t(i);
"""

# =============================================================================
# GAME LOGIC - One frame of physics, collisions, and scoring
# =============================================================================
TICK_SQL = """
BEGIN TRANSACTION;

-- Calculate next head position and status
CREATE TEMP TABLE next_step AS
SELECT 
    s.x + st.vx AS nx,
    s.y + st.vy AS ny,
    st.tick + 1 AS next_tick,
    st.len,
    st.score,
    st.food_x,
    st.food_y,
    (s.x + st.vx = st.food_x AND s.y + st.vy = st.food_y) AS ate_food
FROM snake s, state st
WHERE s.tick = st.tick;

-- Check collision
CREATE TEMP TABLE collision AS
SELECT 
    CASE 
        WHEN nx <= 0 OR nx >= (SELECT W-1 FROM params) OR ny <= 0 OR ny >= (SELECT H-1 FROM params) THEN TRUE
        WHEN EXISTS (SELECT 1 FROM snake WHERE x=ns.nx AND y=ns.ny AND tick > (SELECT tick - len FROM state)) THEN TRUE
        ELSE FALSE 
    END AS crashed
FROM next_step ns;

-- Update State
UPDATE state
SET 
    tick = ns.next_tick,
    score = CASE WHEN ns.ate_food THEN state.score + 1 ELSE state.score END,
    len = CASE WHEN ns.ate_food THEN state.len + 1 ELSE state.len END,
    game_over = c.crashed,
    food_x = CASE WHEN ns.ate_food THEN CAST(1 + random() * (SELECT W-3 FROM params) AS INT) ELSE state.food_x END,
    food_y = CASE WHEN ns.ate_food THEN CAST(1 + random() * (SELECT H-3 FROM params) AS INT) ELSE state.food_y END
FROM next_step ns, collision c;

-- Insert new head (only if not crashed)
INSERT INTO snake (x, y, tick)
SELECT ns.nx, ns.ny, ns.next_tick
FROM next_step ns, collision c
WHERE NOT c.crashed;

-- Cleanup tail
DELETE FROM snake 
WHERE tick <= (SELECT tick - len FROM state);

DROP TABLE next_step;
DROP TABLE collision;

COMMIT;
"""

# =============================================================================
# RENDERING - Generate the visual display purely in SQL
# =============================================================================
RENDER_SQL = """
WITH grid AS (
    SELECT x, y 
    FROM (SELECT unnest(range(0, W)) AS x FROM params), 
         (SELECT unnest(range(0, H)) AS y FROM params)
)
SELECT 
    g.y,
    string_agg(
        CASE 
            WHEN g.y = 0 OR g.y = (SELECT H-1 FROM params) THEN '▀'
            WHEN g.x = 0 OR g.x = (SELECT W-1 FROM params) THEN '█'
            WHEN s.x IS NOT NULL THEN '█'
            WHEN g.x = st.food_x AND g.y = st.food_y THEN '●'
            ELSE ' '
        END, '' ORDER BY g.x
    ) as line
FROM grid g
CROSS JOIN state st
LEFT JOIN snake s ON s.x = g.x AND s.y = g.y
GROUP BY g.y
ORDER BY g.y;
"""

# =============================================================================
# SCORE DISPLAY - Large 3x5 digit patterns
# =============================================================================
DIGITS = {
    0: ["███", "█ █", "█ █", "█ █", "███"],
    1: [" █ ", "██ ", " █ ", " █ ", "███"],
    2: ["███", "  █", "███", "█  ", "███"],
    3: ["███", "  █", "███", "  █", "███"],
    4: ["█ █", "█ █", "███", "  █", "  █"],
    5: ["███", "█  ", "███", "  █", "███"],
    6: ["███", "█  ", "███", "█ █", "███"],
    7: ["███", "  █", "  █", "  █", "  █"],
    8: ["███", "█ █", "███", "█ █", "███"],
    9: ["███", "█ █", "███", "  █", "███"],
}

def draw_digit(stdscr, digit, y, x, color_pair):
    """Draw a large 3x5 digit at the given position."""
    if digit < 0 or digit > 9:
        return
    pattern = DIGITS[digit]
    for i, row in enumerate(pattern):
        try:
            stdscr.addstr(y + i, x, row, color_pair)
        except curses.error:
            pass

def main(stdscr):
    curses.curs_set(0)
    stdscr.nodelay(True)
    curses.start_color()
    curses.use_default_colors()
    
    # Colors
    curses.init_pair(1, 8, -1)             # Grey (Borders)
    curses.init_pair(2, curses.COLOR_GREEN, -1) # Green (Snake)
    curses.init_pair(3, curses.COLOR_RED, -1)   # Red (Food)
    curses.init_pair(4, curses.COLOR_YELLOW, -1) # Yellow (Text/Score)

    con = duckdb.connect(database=":memory:")
    con.execute(SETUP_SQL)

    FPS = 10
    frame_dt = 1.0 / FPS
    last = time.time()
    
    # Input state
    current_vx, current_vy = 1, 0
    
    while True:
        # Handle Input
        ch = stdscr.getch()
        if ch == 27: # ESC
            break
        elif ch == curses.KEY_UP and current_vy != 1:
            current_vx, current_vy = 0, -1
        elif ch == curses.KEY_DOWN and current_vy != -1:
            current_vx, current_vy = 0, 1
        elif ch == curses.KEY_LEFT and current_vx != 1:
            current_vx, current_vy = -1, 0
        elif ch == curses.KEY_RIGHT and current_vx != -1:
            current_vx, current_vy = 1, 0
            
        # Update direction in SQL
        con.execute(f"UPDATE state SET vx={current_vx}, vy={current_vy}")

        # Game Logic
        frame_start = time.time()
        con.execute(TICK_SQL)
        
        # Check Game Over
        game_over = con.execute("SELECT game_over FROM state").fetchone()[0]
        if game_over:
            # Show Game Over screen
            stdscr.attron(curses.color_pair(3) | curses.A_BOLD)
            stdscr.addstr(12, 35, "GAME OVER")
            stdscr.attroff(curses.color_pair(3) | curses.A_BOLD)
            stdscr.addstr(13, 30, "Press ESC to exit")
            stdscr.refresh()
            while True:
                if stdscr.getch() == 27:
                    return
                time.sleep(0.1)

        # Render
        rows = con.execute(RENDER_SQL).fetchall()
        stdscr.erase()
        
        for i, (_, line) in enumerate(rows):
            try:
                for j, char in enumerate(line):
                    if char == '█':
                        # Check if border or snake
                        if j == 0 or j == 79: # Border
                            stdscr.addstr(i, j, char, curses.color_pair(1))
                        else: # Snake
                            stdscr.addstr(i, j, char, curses.color_pair(2) | curses.A_BOLD)
                    elif char == '▀': # Top/Bottom Border
                        stdscr.addstr(i, j, char, curses.color_pair(1))
                    elif char == '●': # Food
                        stdscr.addstr(i, j, char, curses.color_pair(3) | curses.A_BOLD)
                    else:
                        stdscr.addstr(i, j, char)
            except curses.error:
                pass

        # Draw Score
        score = con.execute("SELECT score FROM state").fetchone()[0]
        score_str = str(score)
        # Draw score in top right corner
        for i, digit_char in enumerate(score_str):
            draw_digit(stdscr, int(digit_char), 1, 70 + (i * 4), curses.color_pair(4))

        # Info Text
        try:
            stdscr.addstr(25, 0, "DuckSnake - SQL Snake. Use Arrow Keys.", curses.color_pair(4))
        except curses.error:
            pass

        stdscr.refresh()

        # Frame Limiting
        now = time.time()
        sleep_for = frame_dt - (now - last)
        if sleep_for > 0:
            time.sleep(sleep_for)
        last = time.time()

if __name__ == "__main__":
    curses.wrapper(main)
