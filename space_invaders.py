"""
DuckInvaders - Space Invaders implemented entirely in SQL using DuckDB

MIT License
Copyright (c) 2025 Riccardo Capelli
"""

import time, curses, duckdb, random

# =============================================================================
# GAME SETUP
# =============================================================================
SETUP_SQL = """
CREATE TABLE params (W INTEGER, H INTEGER, PLAYER_Y INTEGER);
INSERT INTO params VALUES (80, 25, 22);

CREATE TABLE state (
  tick INTEGER,
  score INTEGER,
  game_over BOOLEAN,
  player_x INTEGER,
  player_vx INTEGER,
  shoot_cooldown INTEGER,
  alien_dir INTEGER,     -- 1 (right) or -1 (left)
  alien_move_timer INTEGER -- Counter to control alien speed
);

CREATE TABLE aliens (
  id INTEGER,
  x INTEGER,
  y INTEGER,
  alive BOOLEAN
);

CREATE TABLE bullets (
  x INTEGER,
  y INTEGER,
  vy INTEGER -- -1 (up/player), 1 (down/alien)
);

-- Initial State
INSERT INTO state VALUES (
  0,    -- tick
  0,    -- score
  false,-- game_over
  40,   -- player_x
  0,    -- player_vx
  0,    -- shoot_cooldown
  1,    -- alien_dir
  0     -- alien_move_timer
);

-- Initialize Aliens (Rows of 10)
INSERT INTO aliens
SELECT 
  row_idx * 10 + col_idx, -- id
  10 + (col_idx * 4),     -- x (spacing 4)
  2 + (row_idx * 2),      -- y (spacing 2)
  true                    -- alive
FROM range(4) t_r(row_idx), range(10) t_c(col_idx);
"""

# =============================================================================
# GAME LOGIC
# =============================================================================
TICK_SQL = """
BEGIN TRANSACTION;

-- 1. UPDATE PLAYER & COOLDOWN
UPDATE state 
SET 
    player_x = CASE 
        WHEN player_x + player_vx < 1 THEN 1 
        WHEN player_x + player_vx > (SELECT W-2 FROM params) THEN (SELECT W-2 FROM params) 
        ELSE player_x + player_vx 
    END,
    shoot_cooldown = greatest(0, shoot_cooldown - 1),
    tick = tick + 1;

-- 2. SPAWN PLAYER BULLET (If requested and cooldown ready)
-- We use a special flag passed via a temp table or just check a condition? 
-- Actually, we'll handle shooting input by inserting into bullets directly from Python 
-- OR we can have a 'trigger_shoot' column in state. Let's do the latter for purity.
-- For now, let's assume Python inserts the bullet if space is pressed.

-- 3. MOVE BULLETS & CLEANUP
UPDATE bullets SET y = y + vy;
DELETE FROM bullets WHERE y <= 0 OR y >= (SELECT H FROM params);

-- 4. ALIEN LOGIC (Move & Shoot)
-- Calculate if aliens need to move this frame
CREATE TEMP TABLE alien_logic AS
SELECT 
    CASE WHEN alien_move_timer >= 10 THEN 0 ELSE alien_move_timer + 1 END as new_timer,
    CASE WHEN alien_move_timer >= 10 THEN TRUE ELSE FALSE END as should_move
FROM state;

UPDATE state SET alien_move_timer = (SELECT new_timer FROM alien_logic);

-- Check if aliens hit wall to flip direction
CREATE TEMP TABLE wall_hit AS
SELECT count(*) > 0 as hit
FROM aliens a, state s, params p, alien_logic al
WHERE a.alive AND al.should_move
  AND (
    (s.alien_dir = 1 AND a.x >= p.W - 3) OR 
    (s.alien_dir = -1 AND a.x <= 2)
  );

-- Update Alien Positions
UPDATE aliens
SET 
    x = CASE 
        WHEN (SELECT should_move FROM alien_logic) AND NOT (SELECT hit FROM wall_hit) THEN x + (SELECT alien_dir FROM state)
        ELSE x 
    END,
    y = CASE 
        WHEN (SELECT should_move FROM alien_logic) AND (SELECT hit FROM wall_hit) THEN y + 1
        ELSE y 
    END
WHERE alive;

-- Update Alien Direction in State
UPDATE state 
SET alien_dir = CASE WHEN (SELECT hit FROM wall_hit) THEN -alien_dir ELSE alien_dir END
WHERE (SELECT should_move FROM alien_logic);

-- Alien Shooting (Random chance)
INSERT INTO bullets (x, y, vy)
SELECT x, y + 1, 1
FROM aliens
WHERE alive AND random() < 0.005; -- 0.5% chance per frame per alien

-- 5. COLLISIONS
-- Bullet vs Alien
CREATE TEMP TABLE hit_aliens AS
SELECT a.id, b.rowid as bullet_rid
FROM aliens a, bullets b
WHERE a.alive AND b.vy < 0 -- Player bullet
  AND abs(a.x - b.x) <= 1 AND a.y = b.y;

-- Bullet vs Player
CREATE TEMP TABLE hit_player AS
SELECT count(*) > 0 as hit
FROM bullets b, state s, params p
WHERE b.vy > 0 -- Alien bullet
  AND abs(b.x - s.player_x) <= 1 AND b.y = p.PLAYER_Y;

-- Alien vs Player (Invasion success)
CREATE TEMP TABLE invasion AS
SELECT count(*) > 0 as invaded
FROM aliens a, params p
WHERE a.alive AND a.y >= p.PLAYER_Y;

-- Apply Collisions
UPDATE aliens SET alive = false WHERE id IN (SELECT id FROM hit_aliens);
DELETE FROM bullets WHERE rowid IN (SELECT bullet_rid FROM hit_aliens);
UPDATE state SET score = score + (SELECT count(*) * 10 FROM hit_aliens);

-- Check Game Over
UPDATE state 
SET game_over = true 
WHERE (SELECT hit FROM hit_player) OR (SELECT invaded FROM invasion);

-- Cleanup
DROP TABLE alien_logic;
DROP TABLE wall_hit;
DROP TABLE hit_aliens;
DROP TABLE hit_player;
DROP TABLE invasion;

COMMIT;
"""

# =============================================================================
# RENDERING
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
            -- Walls
            WHEN g.y = 0 OR g.y = (SELECT H-1 FROM params) THEN '▀'
            -- Player
            WHEN g.y = (SELECT PLAYER_Y FROM params) AND abs(g.x - s.player_x) <= 1 THEN '┻'
            -- Aliens
            WHEN a.x IS NOT NULL THEN '👾'
            -- Bullets
            WHEN b.x IS NOT NULL THEN '|'
            ELSE ' '
        END, '' ORDER BY g.x
    ) as line
FROM grid g
CROSS JOIN state s
LEFT JOIN aliens a ON a.x = g.x AND a.y = g.y AND a.alive
LEFT JOIN bullets b ON b.x = g.x AND b.y = g.y
GROUP BY g.y
ORDER BY g.y;
"""

# =============================================================================
# SCORE DISPLAY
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
    if digit < 0 or digit > 9: return
    for i, row in enumerate(DIGITS[digit]):
        try: stdscr.addstr(y + i, x, row, color_pair)
        except: pass

def main(stdscr):
    curses.curs_set(0)
    stdscr.nodelay(True)
    curses.start_color()
    curses.use_default_colors()
    
    curses.init_pair(1, 8, -1)             # Grey (Borders)
    curses.init_pair(2, curses.COLOR_GREEN, -1) # Green (Player)
    curses.init_pair(3, curses.COLOR_RED, -1)   # Red (Aliens)
    curses.init_pair(4, curses.COLOR_YELLOW, -1) # Yellow (Bullets/Score)

    con = duckdb.connect(database=":memory:")
    con.execute(SETUP_SQL)

    FPS = 30
    frame_dt = 1.0 / FPS
    last = time.time()
    
    current_vx = 0
    
    while True:
        # Input
        ch = stdscr.getch()
        if ch == 27: break
        
        current_vx = 0
        if ch == curses.KEY_LEFT: current_vx = -1
        elif ch == curses.KEY_RIGHT: current_vx = 1
        
        # Update Player Velocity
        con.execute(f"UPDATE state SET player_vx = {current_vx}")
        
        # Shooting
        if ch == ord(' '):
            # Check cooldown in Python or SQL? Let's just insert if cooldown is 0
            cooldown = con.execute("SELECT shoot_cooldown FROM state").fetchone()[0]
            if cooldown == 0:
                con.execute("""
                    INSERT INTO bullets (x, y, vy) 
                    SELECT player_x, (SELECT PLAYER_Y-1 FROM params), -1 FROM state;
                    UPDATE state SET shoot_cooldown = 10;
                """)

        # Game Logic
        con.execute(TICK_SQL)
        
        # Game Over Check
        if con.execute("SELECT game_over FROM state").fetchone()[0]:
            stdscr.attron(curses.color_pair(3) | curses.A_BOLD)
            stdscr.addstr(12, 35, "GAME OVER")
            stdscr.attroff(curses.color_pair(3) | curses.A_BOLD)
            stdscr.refresh()
            time.sleep(2)
            break

        # Render
        rows = con.execute(RENDER_SQL).fetchall()
        stdscr.erase()
        
        for i, (_, line) in enumerate(rows):
            try:
                for j, char in enumerate(line):
                    if char == '▀':
                        stdscr.addstr(i, j, char, curses.color_pair(1))
                    elif char == '┻':
                        stdscr.addstr(i, j, char, curses.color_pair(2) | curses.A_BOLD)
                    elif char == '👾':
                        stdscr.addstr(i, j, char, curses.color_pair(3) | curses.A_BOLD)
                    elif char == '|':
                        stdscr.addstr(i, j, char, curses.color_pair(4))
                    else:
                        stdscr.addstr(i, j, char)
            except curses.error: pass

        # Score
        score = con.execute("SELECT score FROM state").fetchone()[0]
        score_str = str(score)
        for i, digit_char in enumerate(score_str):
            draw_digit(stdscr, int(digit_char), 1, 70 + (i * 4), curses.color_pair(4))

        stdscr.refresh()

        # Frame Limiting
        now = time.time()
        sleep_for = frame_dt - (now - last)
        if sleep_for > 0: time.sleep(sleep_for)
        last = time.time()

if __name__ == "__main__":
    curses.wrapper(main)
