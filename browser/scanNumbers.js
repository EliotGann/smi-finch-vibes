// Scan numbers typed, pasted or copied: "1146050-1146058, 1146060 #1146062".
const LIMIT = 500;

export function parseNumbers(text) {
  const numbers = [], bad = [];
  for (const token of String(text).split(/[\s,;]+/).filter(Boolean)) {
    const [, from, to] = token.match(/^#?(\d{1,10})(?:[-–:](\d{1,10}))?$/) || [];
    if (!from) bad.push(token);
    else if (!to) numbers.push(+from);
    else if (+to < +from || +to - +from >= LIMIT) bad.push(token);
    else for (let n = +from; n <= +to; n++) numbers.push(n);
  }
  return { numbers: [...new Set(numbers)], bad };
}

// The shortest text that parseNumbers reads back: runs of three or more become ranges.
export function writeNumbers(numbers) {
  const sorted = [...new Set(numbers)].sort((a, b) => a - b), parts = [];
  for (let i = 0; i < sorted.length; ) {
    let j = i;
    while (sorted[j + 1] === sorted[j] + 1) j++;
    if (j - i >= 2) parts.push(`${sorted[i]}-${sorted[j]}`);
    else parts.push(...sorted.slice(i, j + 1));
    i = j + 1;
  }
  return parts.join(', ');
}
