import type { Page } from "@playwright/test";
import { fake, job, pid } from "../src/app/studio/fake";
import { person, shot, thing } from "../src/app/studio/studio";

const id = (n: number) => String(n).padStart(32, "0");
/** A plain drawing, so layouts can be judged without real pictures. */
const picture = (key: string) => {
  const n = [...key].reduce((a, c) => a + c.charCodeAt(0), 0);
  const [hue, x, r] = [(n * 37) % 360, 120 + ((n * 53) % 300), 40 + (n % 40)];
  return `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 640 360" width="640" height="360"><rect width="640" height="360" fill="hsl(${hue} 28% 82%)"/><path d="M0 260 Q160 ${200 + (n % 50)} 320 260 T640 250 V360 H0Z" fill="hsl(${hue} 22% 62%)" stroke="#222" stroke-width="4"/><circle cx="${x}" cy="190" r="${r}" fill="#f3e9d6" stroke="#222" stroke-width="5"/><circle cx="${x - 12}" cy="184" r="4"/><circle cx="${x + 14}" cy="184" r="4"/></svg>`;
};
/** One second of silence. */
const silence = () => {
  const b = Buffer.alloc(44 + 8000);
  b.write("RIFF", 0); b.writeUInt32LE(8036, 4); b.write("WAVEfmt ", 8); b.writeUInt32LE(16, 16); b.writeUInt16LE(1, 20); b.writeUInt16LE(1, 22);
  b.writeUInt32LE(8000, 24); b.writeUInt32LE(8000, 28); b.writeUInt16LE(1, 32); b.writeUInt16LE(8, 34); b.write("data", 36); b.writeUInt32LE(8000, 40); b.fill(128, 44);
  return b;
};
const LINES = ["Fire changed how our ancestors slept, ate and travelled through the night.", "Nobody knows who first kept a flame alive.", "But the traces are there, in burnt bone and blackened stone, deep inside caves that stayed dry for a very long time."];

/** A film that shows every kind of content. Nothing in it was generated. */
export function film(count = 24) {
  const people = [person("Scout", { id: id(1), look: "Round head, big eyes, thin ink lines", hair: "Messy black hair", clothing: "Ochre tunic, teal belt", palette: ["#c98a2b", "#2f7f79"], sheet: "scout.png",
    views: ["front", "side", "three_quarter"].map((view) => ({ view, expression: "", pose: "", model: "", seed: 1, asset: `scout-${view}.png` })) }), person("Old Mara", { id: id(2), look: "Grey braid, tired smile" })];
  const things = [{ ...thing("place", "The dry cave"), id: id(11), look: "A wide cave mouth at dusk", sheet: "cave.png" }, { ...thing("map", "Coast map"), id: id(12), look: "Hand-drawn coast line" }];
  const db = fake(Array.from({ length: count }, (_, i) => shot(LINES[i % 3], {
    id: id(1000 + i), chapter: ["Opening", "The first fires", "What changed"][Math.min(2, Math.floor((i / count) * 3))], prompt: "Scout looks at a small fire in the cave", duration: 3 + (i % 4),
    visual: i % 9 === 8 ? "" : `p${i}.png`, audio: i % 9 === 8 ? "" : `a${i}.wav`, approved: i < 3, cast: [id(1)], elements: i % 4 ? [] : [id(11)], important: i === 4,
    transition: i % 6 === 5 ? "crossfade" : "cut", sounds: i % 5 === 3 ? [{ asset: "s.wav", at: 0.8, gain: 0.5, name: "Whoosh" }] : [], concerns: i === 6 ? ["The left hand has six fingers"] : [],
  })));
  Object.assign(db.cut, { title: "How fire made us human", cast: people, elements: things, target_shots: count, target_seconds: count * 4, music: "m.wav", style: "Ink lines on warm paper, flat colours",
    sources: "[1] Berna 2012, Wonderwerk Cave", review: ["Shot 2 · No source says that nobody knows this"],
    evidence: [{ title: "Microstratigraphic evidence of in situ fire", doi: "10.1000/example", evidence: "Burnt bone and ash were found thirty metres inside the cave." }],
    dossier: { summary: "The oldest secure traces of fire use are about a million years old.", angles: ["Follow one ember through a single night. Every shot asks who keeps it alive.", "Start with a modern kitchen and walk backwards."], angle: "Start with a modern kitchen and walk backwards.",
      claims: [{ text: "Ash was found deep inside Wonderwerk Cave.", sources: [1], status: "supported", note: "" }, { text: "Cooking made brains larger.", sources: [], status: "doubtful", note: "Researchers disagree." }, { text: "Fire was used every night.", sources: [], status: "unchecked", note: "" }] },
    publish: { titles: ["How Fire Made Us Human", "The Night Everything Changed for Our Ancestors and Why It Still Matters Today"], title: "How Fire Made Us Human", description: "A short history of fire.\n\n0:00 Opening\n0:32 The first fires", tags: ["history", "fire", "stone age"],
      thumbnails: [1, 2, 3].map((n) => ({ asset: `t${n}.png`, picture: `u${n}.png`, text: ["FIRST FIRE", "WHO LIT IT?", "ONE NIGHT"][n - 1], prompt: "" })), thumbnail: "t1.png" } });
  db.films = undefined;
  db.assistants = [];
  db.presets = [];
  db.people = [{ ...people[0], id: id(21), kind: "character", source: "studio" }, { ...person("Village well"), id: id(22), kind: "place", look: "Stone well with a wooden roof", source: "studio" }] as typeof db.people;
  db.made = Array.from({ length: 130 }, (_, i) => ({ id: id(5000 + i), project: pid, asset: `g${i}.png`, kind: "picture", url: `/api/studio/projects/${pid}/media/g${i}.png`, reason: "", parent: "", model: i % 3 ? "flux2_klein_4b" : "z_image_base", prompt: `Flat 2D cartoon illustration, thick uneven black ink outlines, simple bold shapes, warm paper texture. Medium shot. A small fire in a cave, version ${i + 1}.`, seed: 100 + i, width: 1024, height: 576, seconds: 8.4, favorite: i % 11 === 0, created: "2026-12-22 09:00:00" })) as unknown as typeof db.made;
  db.queue = [job({ id: "r", project: pid, project_title: "How fire made us human", created: "2026-12-22 09:00:00", updated: "2026-12-22 09:00:00", status: "running", progress: 42, message: "Drawing shot 9 of 24" }), job({ id: "w", action: "narrate", project: pid, project_title: "How fire made us human", created: "2026-12-22 09:00:00", updated: "2026-12-22 09:00:00", status: "queued" }), job({ id: "f", action: "video", project: pid, project_title: "How fire made us human", created: "2026-12-22 09:00:00", updated: "2026-12-22 09:00:00", status: "failed", message: "The graphics card ran out of memory. Try a smaller size." })];
  return db;
}
/** Answer every engine call inside the page. The real engine never hears about this test. */
export async function pretend(page: Page, db = film()) {
  await page.route("**/api/**", async (route) => {
    const r = route.request(), url = new URL(r.url()), path = url.pathname;
    if (/\.(png|jpe?g|webp)$/.test(path)) return route.fulfill({ contentType: "image/svg+xml", body: picture(path.split("/").pop()!) });
    if (/\.(wav|mp3)$/.test(path)) return route.fulfill({ contentType: "audio/wav", body: silence() });
    let body: unknown;
    try { body = r.postDataJSON() ?? undefined; } catch { body = undefined; }
    const a = await db.answer(r.method(), path + url.search, body);
    return route.fulfill({ status: a.status, json: a.data });
  });
  return db;
}
export { pid };
