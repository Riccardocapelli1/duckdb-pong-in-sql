import duckdb
try:
    con = duckdb.connect(":memory:")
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
    """
    con.execute(SETUP_SQL)
    print("Success")
except Exception as e:
    print(e)
