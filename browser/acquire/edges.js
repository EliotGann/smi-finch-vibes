// Absorption edges within SMI's 2.05 to 24 keV, in eV (X-ray Data Booklet).
export const EDGES = { 'P K': 2145.5, 'S K': 2472, 'Mo L3': 2520, 'Cl K': 2822.4, 'Pd L3': 3173, 'Ag L3': 3351, 'K K': 3608.4, 'In L3': 3730, 'Sn L3': 3929,
  'Ca K': 4038.5, 'Te L3': 4341, 'I L3': 4557, 'Ti K': 4966, 'V K': 5465, 'Cr K': 5989, 'Mn K': 6539, 'Fe K': 7112, 'Co K': 7709, 'Ni K': 8333, 'Cu K': 8979,
  'Zn K': 9659, 'W L3': 10207, 'Ga K': 10367, 'Ge K': 11103, 'Pt L3': 11564, 'As K': 11867, 'Au L3': 11919, 'Se K': 12658, 'Pb L3': 13035, 'Br K': 13474,
  'Rb K': 15200, 'Sr K': 16105, 'Y K': 17038, 'Zr K': 17998, 'Nb K': 18986, 'Mo K': 20000, 'Ru K': 22117, 'Rh K': 23220 };

const NAMES = { P: 'phosphorus', S: 'sulfur', Cl: 'chlorine', K: 'potassium', Ca: 'calcium', Ti: 'titanium', V: 'vanadium', Cr: 'chromium', Mn: 'manganese', Fe: 'iron',
  Co: 'cobalt', Ni: 'nickel', Cu: 'copper', Zn: 'zinc', Ga: 'gallium', Ge: 'germanium', As: 'arsenic', Se: 'selenium', Br: 'bromine', Rb: 'rubidium', Sr: 'strontium',
  Y: 'yttrium', Zr: 'zirconium', Nb: 'niobium', Mo: 'molybdenum', Ru: 'ruthenium', Rh: 'rhodium', Pd: 'palladium', Ag: 'silver', In: 'indium', Sn: 'tin', Te: 'tellurium',
  I: 'iodine', W: 'tungsten', Pt: 'platinum', Au: 'gold', Pb: 'lead' };
export const edgeName = (edge) => `${edge} ${EDGES[edge]} eV (${NAMES[edge.split(' ')[0]]})`;

const LOWEST = 2050, HIGHEST = 24000, MIRRORS = 4000; // a scan cannot cross the last, where the mirrors change
const tidy = (step) => (step >= 1 ? +step.toFixed(1) : +step.toFixed(2)) || 0.01;

// From 3 % below the edge to 10 % above, finest within 1 % of it (tender edges: -30 to +50 eV): steps of 5 : 1 : 3, about `count` energies in all.
export function regionsAt(edge, count = 80) {
  const [low, high] = edge < MIRRORS ? [LOWEST, MIRRORS] : [MIRRORS, HIGHEST];
  // Below the mirror change the features lie within some 10 eV, and the range people use is much shorter.
  const around = edge < MIRRORS ? [-30, -4, 10, 50].map((d) => edge + d) : [0.97, 0.99, 1.01, 1.1].map((f) => edge * f);
  const ends = around.map((e) => Math.round(Math.min(high, Math.max(low, e))));
  const parts = [5, 1, 3].map((ratio, i) => ({ from: ends[i], to: ends[i + 1], ratio })).filter((p) => p.to > p.from);
  const fine = parts.reduce((sum, p) => sum + (p.to - p.from) / p.ratio, 0) / (count - 1);
  return { from: String(parts[0].from), rows: parts.map((p) => ({ to: String(p.to), step: String(tidy(fine * p.ratio)) })) };
}

export const energyCount = ({ from, rows }) => 1 + rows.reduce((sum, r, i) => sum + Math.ceil((r.to - (i ? rows[i - 1].to : from)) / r.step - 1e-6), 0);
