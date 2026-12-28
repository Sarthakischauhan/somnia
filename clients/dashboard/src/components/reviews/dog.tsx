"use client";

const COLORS: Record<string, string> = {
  W: "#FFFFFF",
  S: "#CDBBFF",
  K: "#2A1B47",
  P: "#FF8FC2",
  O: "#111111",
};

const AWAKE = `................................
................................
................................
..........W.....W...............
.........WW....WW...............
.........WSW..WSW...............
........WSSW.WSSW...............
........WSSWWWSSW...............
.......WWSSWWWSSWW..............
.......WWWWWWWWWWWW.............
......WWWWWWWWWWWWWW............
......WWWWWWWWWWWWWWW...........
.....WWWWWWWWWWWKKWWWW..........
.....WWWWWWWWWWWKKWWWWWW........
.....WWWWWWWWWWWWWWWWWWWWWW.....
....WWWWWWWWWWWWWWWWWWWWWWWWKK..
....WWWWWWWWWPPWWWWWWWWWWWWWKK..
....WWWWWWWWWWWWWWWKWWWWWWWWW...
....WWWWWWWWWWWWWWWKKKKKKKKK....
...WWWWWWWWWWWWWWWWWWWWPPPW.....
...WWWWWWWWWWWWWWWWWWW.PPP......
...WWWWWWWWWWWWWWWWW....PP......
...WWWWWWWWWWWSSSSS.............
..WWWWWWWWWWWWWWWW..............
..WWWWWWWWWWWWWWWW..............
..WWWWWWWWWWWWWWWW..............
...WWWWWWWWWWWWWWWW.............
..WWWWWWWWWWWWWWWWW.............
..WWWWWWWWWWWWWWWWWW............
..WWWWWWWWWWWWWWWWWW............
..WWWWWWWWWWWWWWWWWWW...........
..WWWWWWWWWWWWWWWWWWW...........`.split("\n");

const ASLEEP = AWAKE.map((row, y) =>
  y === 12
    ? row.replace("KK", "WW")
    : y === 13
      ? row.replace("WKKW", "KKKK")
      : y >= 19 && y <= 21
        ? row.replaceAll("P", ".")
        : row,
);

function outline(rows: string[]): string[] {
  return rows.map((row, y) =>
    [...row]
      .map((c, x) =>
        c !== "."
          ? c
          : [
                [0, 1],
                [0, -1],
                [1, 0],
                [-1, 0],
              ].some(([dx, dy]) => (rows[y + dy]?.[x + dx] ?? ".") !== ".")
            ? "O"
            : ".",
      )
      .join(""),
  );
}

function buildPaths(rows: string[]): Array<[string, string]> {
  const drawn: Record<string, string> = {};
  rows.forEach((row, y) => {
    for (const run of row.matchAll(/([A-Z])\1*/g)) {
      const idx = run.index ?? 0;
      drawn[run[1]] = (drawn[run[1]] ?? "") + `M${idx} ${y}h${run[0].length}v1h-${run[0].length}z`;
    }
  });
  return Object.entries(drawn);
}

const DRAWN = {
  awake: buildPaths(outline(AWAKE)),
  asleep: buildPaths(outline(ASLEEP)),
  tile: buildPaths(AWAKE),
};

export function GarmrrDog({
  pose = "awake",
  size = 30,
  className,
}: {
  pose?: "awake" | "asleep" | "tile";
  size?: number;
  className?: string;
}) {
  return (
    <svg
      className={className ? `garmrr-dog ${className}` : "garmrr-dog"}
      width={size}
      height={size}
      viewBox="0 0 32 32"
      shapeRendering="crispEdges"
      aria-hidden="true"
    >
      {pose === "tile" && <rect width="32" height="32" fill="#6D3FD9" />}
      {DRAWN[pose].map(([color, d]) => (
        <path key={color} fill={COLORS[color]} d={d} />
      ))}
    </svg>
  );
}
