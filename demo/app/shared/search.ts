/**
 * Search text normalisation shared by suggestions and filtering, so "what you see suggested" and "what the search
 * finds" always agree. Case-, accent- and Arabic-variant-insensitive:
 *   Latin: lower case, accents removed (é → e)
 *   Arabic: harakat and tatweel removed; أ إ آ ٱ → ا · ة → ه · ى → ي · ؤ → و · ئ → ي
 */
export function normalizeForSearch(text: string): string {
  return text
    .normalize("NFKD")
    .replace(/[̀-ًͯ-ٰٟـ]/g, "")
    .replace(/[أإآٱ]/g, "ا")
    .replace(/ة/g, "ه")
    .replace(/ى/g, "ي")
    .replace(/ؤ/g, "و")
    .replace(/ئ/g, "ي")
    .toLowerCase()
    .replace(/[\u2018\u2019\u02bc\u0060\u00b4]/g, "'") // phone keyboards type a curly apostrophe: New Year’s = New Year's
    .replace(/\s+/g, " ")
    .trim();
}

/**
 * The same thing said in Arabic and English, so an Arabic search finds the English titles most sources publish (and
 * the other way round). One group per idea; a governorate group also holds its wilayats ("ظفار" finds Salalah).
 * Words are normalised on load, so spelling variants (أ/ا, ة/ه) need no extra entries.
 */
const SYNONYM_GROUPS: string[][] = [
  ["حفل", "حفلة", "حفلات", "concert", "concerts", "live"],
  ["معرض", "معارض", "exhibition", "expo", "exhibitions"],
  ["مهرجان", "مهرجانات", "festival", "carnival", "كرنفال"],
  ["مؤتمر", "conference", "congress", "كونجرس", "summit", "قمة"],
  ["منتدى", "ملتقى", "forum"],
  ["ندوة", "symposium", "seminar"],
  ["ورشة", "workshop"],
  ["سباق", "race", "racing", "run"],
  ["ماراثون", "marathon"],
  ["هجن", "camel", "camels", "الهجن"],
  ["خيل", "خيول", "horse", "cavalry", "الخيالة"],
  ["رالي", "rally", "باها", "baja"],
  ["أوبرا", "opera", "دار الأوبرا"],
  ["مسرح", "theatre", "theater"],
  ["رياضة", "sports", "sport"],
  ["رأس السنة", "new year", "new year's eve", "nye"],
  ["رمضان", "ramadan"],
  ["عيد", "eid"],
  ["أطفال", "عائلة", "kids", "family", "children"],
  ["فن", "فنون", "art", "arts", "gallery"],
  ["متحف", "museum"],
  ["ليلة", "ليالي", "night", "nights", "eve"],
  // event names people search in the other language
  ["ليالي مسقط", "muscat nights"],
  ["الرجل الحديدي", "ironman"],
  ["سندباد", "sindbad"],
  ["جسور", "jusoor"],
  ["مجوهرات", "المجوهرات", "jewellery", "jewelry"],
  ["الميلاد", "عيد الميلاد", "christmas"],
  ["شتاء مسندم", "musandam winter"],
];

/**
 * Places, one way: a governorate finds every wilayat and neighbourhood in it ("ظفار" finds Salalah), but a
 * neighbourhood finds only itself ("Qurum" does not widen to all of Muscat).
 */
const PLACE_TREE: { area: string[]; within: string[][] }[] = [
  { area: ["مسقط", "muscat"], within: [["مطرح", "muttrah"], ["السيب", "seeb"], ["بوشر", "bawshar", "bousher"], ["القرم", "qurum"], ["العامرات", "amerat"], ["قريات", "qurayyat"], ["السيفة", "sifah"]] },
  { area: ["ظفار", "dhofar"], within: [["صلالة", "salalah"], ["ثمريت", "thumrait"], ["شليم", "shaleem"], ["مرباط", "mirbat"], ["طاقة", "taqah"]] },
  { area: ["الداخلية", "dakhiliyah"], within: [["نزوى", "nizwa"], ["بهلاء", "bahla"], ["أدم", "adam"], ["بركة الموز", "birkat al mouz"], ["الجبل الأخضر", "jabal akhdar"], ["سمائل", "samail"]] },
  { area: ["شمال الباطنة", "north batinah"], within: [["صحار", "sohar"], ["شناص", "shinas"], ["صحم", "saham"], ["الخابورة", "khabourah"]] },
  { area: ["جنوب الباطنة", "south batinah"], within: [["بركاء", "barka"], ["الرستاق", "rustaq"], ["العوابي", "awabi"], ["المصنعة", "musanaah"], ["نخل", "nakhal"], ["الفليج", "fulaij"]] },
  { area: ["شمال الشرقية", "north sharqiyah"], within: [["بدية", "bidiyah", "bidiya"], ["إبراء", "ibra"], ["المضيبي", "mudhaibi"], ["القابل", "qabil"]] },
  { area: ["جنوب الشرقية", "south sharqiyah"], within: [["صور", "sur"], ["مصيرة", "masirah"], ["جعلان", "jaalan"]] },
  { area: ["الظاهرة", "dhahirah"], within: [["عبري", "ibri"], ["حمراء الدروع", "hamra al duru"], ["ينقل", "yanqul"]] },
  { area: ["الوسطى", "wusta"], within: [["الدقم", "duqm"], ["هيما", "haima"]] },
  { area: ["مسندم", "musandam"], within: [["خصب", "khasab"], ["دبا", "dibba"]] },
  { area: ["البريمي", "buraimi"], within: [["محضة", "mahdah"]] },
];

const SYNONYMS = new Map<string, string[]>();
const add = (from: string[], to: string[]) => {
  for (const f of from) SYNONYMS.set(f, [...new Set([...(SYNONYMS.get(f) ?? []), ...to])]);
};
for (const group of SYNONYM_GROUPS) {
  const forms = group.map(normalizeForSearch);
  add(forms, forms);
}
for (const { area, within } of PLACE_TREE) {
  const areaForms = area.map(normalizeForSearch);
  const places = within.map((p) => p.map(normalizeForSearch));
  add(areaForms, [...areaForms, ...places.flat()]);                // the governorate reaches into its places
  for (const forms of places) add(forms, forms);                    // a place stays a place
}

/** Phrases first ("رأس السنة", "new year"), then words; each comes back with every form it may be written in. */
function queryTerms(q: string): string[][] {
  let rest = ` ${q} `;
  const terms: string[][] = [];
  const phrases = [...SYNONYMS.keys()].filter((k) => k.includes(" ")).sort((a, b) => b.length - a.length);
  for (const phrase of phrases) {
    if (rest.includes(` ${phrase} `)) {
      terms.push(SYNONYMS.get(phrase)!);
      rest = rest.replace(` ${phrase} `, " ");
    }
  }
  for (const word of rest.trim().split(" ").filter(Boolean)) {
    const bare = word.length > 4 && word.startsWith("ال") ? word.slice(2) : word; // a leading "ال" is optional
    terms.push([...new Set([word, bare, ...(SYNONYMS.get(word) ?? []), ...(SYNONYMS.get(bare) ?? []), ...(SYNONYMS.get(`ال${word}`) ?? [])])]);
  }
  return terms;
}

/**
 * How well `query` matches (every query word must be found somewhere, in Arabic or English):
 *   0 label starts with it · 1 a word in the label starts with it · 2 label contains it, or all its words in any order
 *   3 some words only in the extra keywords · null no match
 */
export function matchRank(label: string, query: string, keywords = ""): number | null {
  const q = normalizeForSearch(query);
  if (!q) return null;
  const l = normalizeForSearch(label);
  const all = `${l} ${normalizeForSearch(keywords)}`;
  const terms = queryTerms(q);
  const typed = new Set(q.split(" "));
  // the word typed matches anywhere ("ealth"); a short Latin synonym only as a whole word ("art" is not in "start")
  const has = (text: string, f: string) =>
    typed.has(f) || !/^[a-z' ]{1,4}$/.test(f) ? text.includes(f) : new RegExp(`(^|[^a-z])${f}($|[^a-z])`).test(text);
  if (!terms.every((forms) => forms.some((f) => has(all, f)))) return null;
  if (l.startsWith(q)) return 0;
  if (l.split(/[\s\-–—·,()/&]+/).some((w) => w.startsWith(q))) return 1;
  if (l.includes(q) || terms.every((forms) => forms.some((f) => has(l, f)))) return 2; // all words in the label
  return 3;
}
