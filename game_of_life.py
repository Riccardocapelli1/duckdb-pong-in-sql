"""
DuckLife - Conway's Game of Life implemented entirely in SQL using DuckDB

MIT License
Copyright (c) 2025 Riccardo Capelli
"""

import time, curses, duckdb, random

# =============================================================================
# GAME SETUP
# =============================================================================
SETUP_SQL = """
CREATE TABLE params (W INTEGER, H INTEGER);
INSERT INTO params VALUES (80, 25);

CREATE TABLE cells (x INTEGER, y INTEGER);

-- Initialize with random noise
INSERT INTO cells
SELECT x, y
FROM (
    SELECT 
        unnest(range(80)) as x, 
        unnest(range(25)) as y
)
WHERE random() < 0.2;
"""

RESET_SQL = """
DELETE FROM cells;
INSERT INTO cells
SELECT x, y
FROM (
    SELECT 
        unnest(range(80)) as x, 
        unnest(range(25)) as y
)
WHERE random() < 0.2;
"""

CLEAR_SQL = "DELETE FROM cells;"

# =============================================================================
# GAME LOGIC
# =============================================================================
TICK_SQL = """
BEGIN TRANSACTION;

CREATE TEMP TABLE next_gen AS
WITH offsets AS (
    SELECT * FROM (VALUES (-1,-1), (-1,0), (-1,1), (0,-1), (0,1), (1,-1), (1,0), (1,1)) AS t(dx, dy)
),
neighbor_counts AS (
    SELECT 
        c.x + o.dx AS x, 
        c.y + o.dy AS y,
        count(*) as n
    FROM cells c, offsets o
    GROUP BY 1, 2
)
SELECT nc.x, nc.y
FROM neighbor_counts nc
LEFT JOIN cells c ON nc.x = c.x AND nc.y = c.y
JOIN params p ON 1=1
WHERE 
  nc.x >= 0 AND nc.x < p.W AND nc.y >= 0 AND nc.y < p.H
  AND (
    (c.x IS NOT NULL AND nc.n IN (2, 3)) -- Survival
    OR 
    (c.x IS NULL AND nc.n = 3) -- Reproduction
  );

DELETE FROM cells;
INSERT INTO cells SELECT * FROM next_gen;
DROP TABLE next_gen;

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
            WHEN c.x IS NOT NULL THEN '█'
            ELSE ' '
        END, '' ORDER BY g.x
    ) as line
FROM grid g
LEFT JOIN cells c ON c.x = g.x AND c.y = g.y
GROUP BY g.y
ORDER BY g.y;
"""

def main(stdscr):
    curses.curs_set(0)
    stdscr.nodelay(True)
    curses.start_color()
    curses.use_default_colors()
    
    curses.init_pair(1, curses.COLOR_GREEN, -1) # Live cells
    curses.init_pair(2, curses.COLOR_YELLOW, -1) # Text
    
    con = duckdb.connect(database=":memory:")
    con.execute(SETUP_SQL)

    FPS = 10
    frame_dt = 1.0 / FPS
    last = time.time()
    paused = False
    
    while True:
        ch = stdscr.getch()
        if ch == 27: break # ESC
        elif ch == ord('r'): con.execute(RESET_SQL)
        elif ch == ord('c'): con.execute(CLEAR_SQL)
        elif ch == ord(' '): paused = not paused
        
        if not paused:
            con.execute(TICK_SQL)
            
        rows = con.execute(RENDER_SQL).fetchall()
        
        stdscr.erase()
        for i, (line,) in enumerate(rows):
            try:
                # Draw line char by char to colorize
                stdscr.addstr(i, 0, line, curses.color_pair(1))
            except: pass
            
        # Info
        status = "PAUSED" if paused else "RUNNING"
        info = f"DuckLife - Game of Life | {status} | [R]eset [C]lear [Space]Pause [ESC]Exit"
        try:
            stdscr.addstr(25, 0, info, curses.color_pair(2))
            
            # Count population
            pop = con.execute("SELECT count(*) FROM cells").fetchone()[0]
            stdscr.addstr(25, 65, f"Pop: {pop}", curses.color_pair(2))
        except: pass

        stdscr.refresh()

        now = time.time()
        sleep_for = frame_dt - (now - last)
        if sleep_for > 0: time.sleep(sleep_for)
        last = time.time()

if __name__ == "__main__":
    curses.wrapper(main)
