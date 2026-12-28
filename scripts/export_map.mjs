// Make src/store/map.json from the 3D store, which is a separate project.
//
//     node scripts/export_map.mjs ../digital-twin
//
// The map is a grid of small squares: "." is floor and "#" is blocked. A robot fits where a
// walking person fits, so the 3D store's own collision check decides which is which.

import { readFileSync, writeFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { pathToFileURL } from 'node:url';

const CELL = 0.2; // metres
const REACH = 0.45; // how far in front of a shelf label the robot stops
const PACKING = { x: 22, y: 9.4 };
const CHARGING = { x: 23, y: 1.5 };
const FRONT = { high: [0, 1], low: [0, -1], right: [1, 0], left: [-1, 0] };

const store = resolve(process.argv[2]);
const load = (file) => import(pathToFileURL(`${store}/src/${file}`));
const { openScene } = await load('layout/open-scene.ts');
const { allLocations } = await load('layout/equipment.ts');
const { isFree, obstaclesFrom } = await load('player/collide.ts');

const layout = JSON.parse(readFileSync(`${store}/data/layout.json`, 'utf8'));
const scene = openScene(layout);
const things = [...scene.blocks, ...scene.equipment.map((item) => item.box ?? item)];
const obstacles = obstaclesFrom(things.filter((thing) => thing.width && thing.depth));
const area = { x: 0, y: 0, width: layout.size.width, depth: layout.size.depth };

const columns = Math.round(area.width / CELL);
const rows = Math.round(area.depth / CELL);
const middle = (index) => (index + 0.5) * CELL;
const floor = Array.from({ length: rows }, (_, row) =>
  Array.from({ length: columns }, (_, column) =>
    isFree({ x: middle(column), y: middle(row) }, obstacles, area) ? '.' : '#',
  ).join(''),
);

/** The closest floor square to a point, and how many metres away it is. */
function closestFloor({ x, y }) {
  let best = { gap: Infinity };
  for (let row = 0; row < rows; row++) {
    for (let column = 0; column < columns; column++) {
      const gap = Math.hypot(middle(column) - x, middle(row) - y);
      if (floor[row][column] === '.' && gap < best.gap) best = { gap, cell: [column, row] };
    }
  }
  return best;
}

const shelves = {};
let farthest = 0;
for (const { code, label, facing } of allLocations(scene, layout.racks)) {
  const [right, down] = FRONT[facing];
  const { gap, cell } = closestFloor({ x: label.x + right * REACH, y: label.y + down * REACH });
  shelves[code] = cell;
  farthest = Math.max(farthest, gap);
}

const map = {
  cellMetres: CELL,
  packing: closestFloor(PACKING).cell,
  charging: closestFloor(CHARGING).cell,
  floor,
  shelves,
};
const lines = Object.entries(map).map(([key, value]) => {
  if (key === 'floor') return `"floor": [\n${value.map((row) => `  "${row}"`).join(',\n')}\n]`;
  if (key !== 'shelves') return `"${key}": ${JSON.stringify(value)}`;
  const entries = Object.entries(value).map(([code, cell]) => `  "${code}": ${JSON.stringify(cell)}`);
  return `"shelves": {\n${entries.join(',\n')}\n}`;
});
writeFileSync(new URL('../src/store/map.json', import.meta.url), `{\n${lines.join(',\n')}\n}\n`);
console.log(`${columns} x ${rows} squares, ${Object.keys(shelves).length} shelf spots`);
console.log(`Farthest stop from its ideal place: ${farthest.toFixed(2)} m`);
