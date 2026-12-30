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

// Coarse before and after, fine at the edge.
export const regionsAt = (e) => ({ from: String(Math.round(e) - 60), rows: [{ to: String(Math.round(e) - 10), step: '10' },
  { to: String(Math.round(e) + 20), step: '3' }, { to: String(Math.round(e) + 90), step: '14' }] });
