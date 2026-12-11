export default function counterDisplayName(counter) {
  const name = String(counter?.name || '').trim();
  const number = counter?.counter_number;
  if (!name || number === undefined || number === null) return name;

  const prefix = new RegExp(
    `^Counter\\s*#?\\s*${String(number)}(?:\\s*[-–—:]\\s*|\\s+|$)`,
    'i',
  );
  return name.replace(prefix, '').trim();
}
