// Search matching shared by the suggestions and the calendar filter.
import { test } from "node:test";
import assert from "node:assert/strict";
import { matchRank, normalizeForSearch } from "../app/shared/search.ts";

test("normalisation ignores case, accents and Arabic letter variants", () => {
  assert.equal(normalizeForSearch("  Café  MUSCAT "), "cafe muscat");
  assert.equal(normalizeForSearch("أُمسية إبداع آمنة"), normalizeForSearch("امسيه ابداع امنه"));
  assert.equal(normalizeForSearch("مستشفى"), normalizeForSearch("مستشفي"));
  assert.equal(normalizeForSearch("عمـــان"), "عمان"); // tatweel removed
});

test("ranking: starts-with < word-start < contains < keyword-only; every word must match", () => {
  assert.equal(matchRank("Oman Health Exhibition", "oman"), 0);
  assert.equal(matchRank("Oman Health Exhibition", "health"), 1);
  assert.equal(matchRank("Oman Health Exhibition", "ealth"), 2);
  assert.equal(matchRank("COMEX 2027", "ocec", "Oman Convention & Exhibition Centre (OCEC)"), 3);
  assert.equal(matchRank("Oman Health Exhibition", "health oman"), 2);
  assert.equal(matchRank("Oman Health Exhibition", "health dubai"), null);
  assert.equal(matchRank("Oman Health Exhibition", "   "), null);
});

test("Arabic searches find English titles, and a governorate finds its wilayats", () => {
  assert.notEqual(matchRank("Muscat International Jewellery Exhibition", "معرض"), null);
  assert.notEqual(matchRank("Saint Levant Live in Concert", "حفل"), null);
  assert.notEqual(matchRank("New Year's Eve at Kempinski Hotel Muscat", "رأس السنة"), null);
  assert.notEqual(matchRank("Dhofar Marathon 2026", "ماراثون"), null);
  assert.notEqual(matchRank("Oman International Baja", "باها"), null);
  assert.notEqual(matchRank("Sindbad: The Omani Sailor", "الأوبرا", "Royal Opera House Muscat"), null);
  assert.notEqual(matchRank("Dhofar Marathon 2026", "صلالة", "Salalah"), null);
  assert.notEqual(matchRank("سباق ثمريت التنافسي", "ظفار"), null);           // governorate → wilayat
  assert.notEqual(matchRank("Ramadan Nights Bazaar", "رمضان"), null);
  assert.notEqual(matchRank("Rasha Rizk", "concert", "Lifestyle & Culture concert"), null);
});

test("short synonyms match whole words only", () => {
  assert.equal(matchRank("Startup Pitch Night", "فن"), null);                 // "art" is not inside "startup"
  assert.notEqual(matchRank("Contemporary Art Show", "فن"), null);
  assert.equal(matchRank("Measure twice", "صور"), null);                      // "sur" is not inside "measure"
});

test("longer Arabic phrases and one-way places", () => {
  assert.notEqual(matchRank("New Year's Eve at Kempinski Hotel Muscat", "ليلة رأس السنة"), null);
  assert.notEqual(matchRank("ULTRA 5K 4th edition", "القرم", "Qurum Beach Walkway, Madinat Al Sultan Qaboos"), null);
  assert.equal(matchRank("Saint Levant Live in Concert", "القرم", "Oman Automobile Association, Muscat"), null); // Qurum ≠ all Muscat
  assert.notEqual(matchRank("ULTRA 5K 4th edition", "مسقط", "Qurum Beach Walkway"), null);                  // Muscat ⊃ Qurum
});

test("event names across languages, curly apostrophes, and the festival before its nights", () => {
  assert.notEqual(matchRank("Experience Oman IRONMAN Oman", "الرجل الحديدي"), null);
  assert.notEqual(matchRank("Sindbad: The Omani Sailor", "سندباد"), null);
  assert.notEqual(matchRank("Jusoor 2 (art exhibition)", "جسور"), null);
  assert.notEqual(matchRank("The 15th Muscat International Jewelry Exhibition", "المجوهرات"), null);
  assert.notEqual(matchRank("Muscat International Jewellery Exhibition", "jewelry"), null);
  assert.notEqual(matchRank("WMC Christmas and New Year celebration", "الميلاد"), null);
  assert.notEqual(matchRank("New Year's Eve at Kempinski Hotel Muscat", "New Year’s Eve"), null);   // curly apostrophe
  assert.notEqual(matchRank("Muscat Nights 2027", "ليالي مسقط"), null);
  assert.equal(matchRank("Dhol E Disco New Year's Eve in Muscat", "ليالي مسقط"), null);
});
