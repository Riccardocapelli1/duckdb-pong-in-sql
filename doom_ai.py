"""
DuckDoom AI - A Raycasting 3D Engine with Enemies implemented in SQL

MIT License
Copyright (c) 2025 Riccardo Capelli
"""

import time, curses, duckdb, math, random

# =============================================================================
# GAME SETUP
# =============================================================================
SETUP_SQL = """
CREATE TABLE params (W INTEGER, H INTEGER, FOV DOUBLE);
INSERT INTO params VALUES (80, 25, 1.0); -- FOV in radians (approx 60 deg)

CREATE TABLE map (x INTEGER, y INTEGER, type INTEGER);

-- Generate a simple maze/room
-- Borders
INSERT INTO map SELECT x, 0, 1 FROM range(0, 20) t(x);
INSERT INTO map SELECT x, 19, 1 FROM range(0, 20) t(x);
INSERT INTO map SELECT 0, y, 1 FROM range(0, 20) t(y);
INSERT INTO map SELECT 19, y, 1 FROM range(0, 20) t(y);
-- Pillars
INSERT INTO map VALUES (5, 5, 1), (14, 5, 1), (5, 14, 1), (14, 14, 1);
INSERT INTO map VALUES (6, 5, 1), (14, 6, 1), (5, 13, 1), (13, 14, 1);
-- Central block
INSERT INTO map SELECT 10, y, 1 FROM range(8, 12) t(y);
INSERT INTO map SELECT x, 10, 1 FROM range(8, 12) t(x);

-- Random Enemies (Type 2)
-- Insert 5 random enemies in empty spots
INSERT INTO map 
WITH candidates AS (
    SELECT 
        CAST(1 + random() * 18 AS INT) as x,
        CAST(1 + random() * 18 AS INT) as y,
        2 as type
    FROM range(10)
)
SELECT x, y, type 
FROM candidates
WHERE (x, y) NOT IN (SELECT x, y FROM map);

CREATE TABLE player (
  x DOUBLE,
  y DOUBLE,
  dir DOUBLE, -- Angle in radians
  rot_speed DOUBLE,
  move_speed DOUBLE,
  score INTEGER
);

INSERT INTO player VALUES (2.5, 2.5, 0.5, 0.1, 0.2, 0);

CREATE TABLE rays (
  col_idx INTEGER,
  angle_offset DOUBLE
);

-- Pre-calculate ray angles for 80 columns
INSERT INTO rays 
SELECT 
  i, 
  (i - 40.0) / 40.0 * (SELECT FOV/2 FROM params) 
FROM range(80) t(i);

CREATE TABLE wall_hits (
  col_idx INTEGER,
  dist DOUBLE,
  type INTEGER,
  hit_x INTEGER,
  hit_y INTEGER
);
"""

# =============================================================================
# GAME LOGIC & RAYCASTING
# =============================================================================
TICK_SQL = """
BEGIN TRANSACTION;

-- 1. AI MOVEMENT
-- Simple "Roomba" AI: Move forward. If blocked, rotate random amount.
CREATE TEMP TABLE ai_decision AS
WITH probe AS (
    SELECT 
        p.x + cos(p.dir) * (p.move_speed * 2) as check_x,
        p.y + sin(p.dir) * (p.move_speed * 2) as check_y
    FROM player p
),
collision AS (
    SELECT count(*) > 0 as hit
    FROM probe pr, map m
    WHERE CAST(pr.check_x AS INTEGER) = m.x 
      AND CAST(pr.check_y AS INTEGER) = m.y
      AND m.type = 1 -- Only collide with walls, not enemies (ghost mode for enemies?)
                     -- Actually let's collide with everything for simplicity
)
SELECT 
    CASE WHEN hit THEN 0 ELSE 1 END as move_mult,
    CASE WHEN hit THEN (random() - 0.5) * 1.0 ELSE 0 END as rot_add
FROM collision;

UPDATE player
SET 
    x = x + cos(dir) * move_speed * (SELECT move_mult FROM ai_decision),
    y = y + sin(dir) * move_speed * (SELECT move_mult FROM ai_decision),
    dir = dir + (SELECT rot_add FROM ai_decision);

DROP TABLE ai_decision;

-- 2. RAYCASTING
DELETE FROM wall_hits;

INSERT INTO wall_hits
WITH RECURSIVE 
  steps AS (SELECT unnest(range(0, 200)) / 10.0 AS dist),
  ray_points AS (
    SELECT 
      r.col_idx,
      s.dist,
      p.x + cos(p.dir + r.angle_offset) * s.dist AS rx,
      p.y + sin(p.dir + r.angle_offset) * s.dist AS ry
    FROM rays r, player p, steps s
  ),
  hits AS (
    SELECT 
      rp.col_idx,
      rp.dist,
      m.type,
      m.x, m.y
    FROM ray_points rp
    JOIN map m ON m.x = CAST(rp.rx AS INTEGER) AND m.y = CAST(rp.ry AS INTEGER)
  ),
  closest_hits AS (
    SELECT 
        col_idx, 
        min(dist) as min_dist
    FROM hits
    GROUP BY col_idx
  )
SELECT 
  h.col_idx,
  h.dist * cos(r.angle_offset) as dist, -- Fix fisheye
  h.type,
  h.x,
  h.y
FROM closest_hits ch
JOIN hits h ON h.col_idx = ch.col_idx AND h.dist = ch.min_dist
JOIN rays r ON r.col_idx = h.col_idx;

-- 3. SHOOTING LOGIC
-- If the center ray (col 40) hits an enemy (type 2) within range, kill it!
CREATE TEMP TABLE kill_event AS
SELECT hit_x, hit_y 
FROM wall_hits 
WHERE col_idx = 40 
  AND type = 2 
  AND dist < 15.0;

-- Remove killed enemy
DELETE FROM map 
WHERE (x, y) IN (SELECT hit_x, hit_y FROM kill_event);

-- Update score
UPDATE player 
SET score = score + (SELECT count(*) FROM kill_event);

-- Respawn enemy if killed (keep game going)
INSERT INTO map
SELECT 
    CAST(1 + random() * 18 AS INT),
    CAST(1 + random() * 18 AS INT),
    2
FROM kill_event
WHERE (SELECT count(*) FROM kill_event) > 0;

DROP TABLE kill_event;

COMMIT;
"""

# =============================================================================
# RENDERING
# =============================================================================
RENDER_SQL = """
WITH screen AS (
    SELECT 
        y,
        string_agg(
            CASE 
                -- Ceiling
                WHEN y < (p.H / 2.0) - (p.H / (wh.dist + 0.1)) THEN ' ' 
                -- Floor
                WHEN y > (p.H / 2.0) + (p.H / (wh.dist + 0.1)) THEN 
                    CASE 
                        WHEN (y + x) % 2 = 0 THEN '.' 
                        ELSE ' ' 
                    END
                -- Wall / Enemy
                ELSE 
                    CASE 
                        WHEN wh.type = 2 THEN '👹' -- Enemy
                        WHEN wh.dist < 2 THEN '█'
                        WHEN wh.dist < 4 THEN '▓'
                        WHEN wh.dist < 6 THEN '▒'
                        ELSE '░'
                    END
            END, '' ORDER BY x
        ) as line
    FROM params p
    CROSS JOIN (SELECT unnest(range(0, 80)) AS x) t_x
    CROSS JOIN (SELECT unnest(range(0, 25)) AS y) t_y
    LEFT JOIN wall_hits wh ON wh.col_idx = t_x.x
    GROUP BY y
)
SELECT line FROM screen ORDER BY y;
"""

def main(stdscr):
    curses.curs_set(0)
    stdscr.nodelay(True)
    curses.start_color()
    curses.use_default_colors()
    
    curses.init_pair(1, curses.COLOR_WHITE, -1)
    curses.init_pair(2, curses.COLOR_CYAN, -1) 
    curses.init_pair(3, curses.COLOR_RED, -1) # Enemy color
    
    con = duckdb.connect(database=":memory:")
    con.execute(SETUP_SQL)

    FPS = 15
    frame_dt = 1.0 / FPS
    last = time.time()
    
    while True:
        if stdscr.getch() == 27: break
        
        con.execute(TICK_SQL)
        rows = con.execute(RENDER_SQL).fetchall()
        
        stdscr.erase()
        for i, (line,) in enumerate(rows):
            try:
                # Simple color parsing: if line contains 👹, maybe color it red?
                # For now just print.
                stdscr.addstr(i, 0, line)
            except: pass
            
        # Draw Mini-map overlay
        try:
            px, py, pdir, score = con.execute("SELECT x, y, dir, score FROM player").fetchone()
            
            # Draw map dots
            map_rows = con.execute("SELECT x, y, type FROM map").fetchall()
            for mx, my, mtype in map_rows:
                if mx < 20 and my < 20:
                    char = "█" if mtype == 1 else "E"
                    color = curses.color_pair(1) if mtype == 1 else curses.color_pair(3)
                    stdscr.addstr(my, mx, char, color | curses.A_DIM)
            
            # Draw player
            stdscr.addstr(int(py), int(px), "P", curses.color_pair(2) | curses.A_BOLD)
            
            # Draw ray direction
            dx = int(px + math.cos(pdir) * 2)
            dy = int(py + math.sin(pdir) * 2)
            stdscr.addstr(dy, dx, "+", curses.color_pair(2))
            
            # Score
            stdscr.addstr(24, 60, f"SCORE: {score}", curses.color_pair(3) | curses.A_BOLD)
            
        except: pass

        stdscr.addstr(24, 0, "DuckDoom AI - Enemies & Shooting", curses.color_pair(2))
        stdscr.refresh()

        now = time.time()
        sleep_for = frame_dt - (now - last)
        if sleep_for > 0: time.sleep(sleep_for)
        last = time.time()

if __name__ == "__main__":
    curses.wrapper(main)
