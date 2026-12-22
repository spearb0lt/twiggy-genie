/** One photo per dish, served by Unsplash's image CDN (free Unsplash licence). Pictures are illustrative:
 *  the dataset has none. [photo id, photographer's Unsplash username] */
const PHOTOS: Record<string, [string, string]> = {
  "Masala Dosa": ["1694849789325-914b71ab4075", "zoshuacolah"], "Mysore Masala Dosa": ["1743517894265-c86ab035adef", "zoshuacolah"],
  "Chettinad Chicken": ["1710091691771-96b2e6d17dac", "kalpa_mahagamage"], "Rava Upma": ["1630409349197-b733a524b24e", "chefmariii"],
  "Idli Sambar": ["1680359871322-aabe6b33eff5", "prateekjaiswal"], "Medu Vada": ["1730191843435-073792ba22bc", "kalakriti_productions"],
  "Lemon Rice": ["1712771531294-0a01b7a73691", "litoondev"], "Veg Manchurian": ["1738608084602-f9543952188e", "coolzero1"],
  "Kung Pao Chicken": ["1776729851079-686daa8ff9aa", "tommaomaoer"], "Chilli Paneer": ["1690401767645-595de0e0e5f8", "pixelsnap_visualz"],
  "Schezwan Fried Rice": ["1789990653700-231660c2fb62", "zoshuacolah"], "Egg Fried Rice": ["1647093953000-9065ed6f85ef", "iosipratama"],
  "Veg Hakka Noodles": ["1789990662414-f607ba6405f3", "zoshuacolah"], "Paneer Biryani": ["1789992252165-28c05878c442", "zoshuacolah"],
  "Egg Biryani": ["1681546897975-592f87121960", "elder_biryani"], "Veg Dum Biryani": ["1596560520688-e1ecc9da2099", "mekalluakella"],
  "Mutton Biryani": ["1633945274405-b6c8069047b0", "shouravsheikh"], "Hyderabadi Chicken Biryani": ["1631515243349-e0cb75fb8d3a", "chefmariii"],
  "Pav Bhaji": ["1753357303396-704b5abe8945", "pavan_09"], "Vada Pav": ["1750767396956-da1796f33ad1", "zoshuacolah"],
  "Pani Puri": ["1708782340380-a1615fb5b250", "rimshaj123"], "Dabeli": ["1631451457509-454a498df1c0", "mekalluakella"],
  "Bhel Puri": ["1788620644939-6f3158c6fb01", "zoshuacolah"], "Chicken Kathi Roll": ["1719282431723-9d0f4370d4bc", "bayuajiabiyu"],
  "Sprouts Chaat": ["1622732777601-e744c3401d44", "pixel_is_fun"], "Paneer Tikka Salad": ["1567188040759-fb8a883dc6d8", "sonance"],
  "Millet Khichdi": ["1630409349416-24884761a307", "chefmariii"], "Grilled Chicken Bowl": ["1704224991701-146f8edae1ac", "negar_mz"],
  "Quinoa Salad": ["1623428187969-5da2dcea5ebf", "northernstatemedia"], "Rasmalai": ["1694402594431-23c594be1745", "ifakhter"],
  "Fruit Custard": ["1622814651041-b9a3c54d60ab", "grissphoto"], "Peanut Chikki": ["1772985503334-62b9690905c5", "tamanna_rumee"],
  "Gulab Jamun": ["1681476747916-8a8fc7e2001e", "anish__takke"], "Chocolate Brownie": ["1636743715220-d8f8dd900b87", "myphotoland"],
  "Jeera Rice": ["1627552313112-3720a0cfae25", "bijon995"], "Chole Bhature": ["1789990642580-58a36f812d11", "zoshuacolah"],
  "Dal Makhani": ["1789983665266-f1a6ea13b311", "chetanya_designs"], "Aloo Paratha": ["1683533743190-89c9b19f9ea6", "ananthan8110"],
  "Rogan Josh": ["1559203244-78de52adba0e", "iamtechvk"], "Butter Chicken": ["1603894584373-5ac82b2ae398", "potofgold07"],
  "Paneer Butter Masala": ["1631452180539-96aca7d48617", "mekalluakella"], "Kadai Paneer": ["1708782341807-ed35fc16b4ea", "rimshaj123"],
  "Veg Thali": ["1742281257687-092746ad6021", "zoshuacolah"], "Fish Fry": ["1766556403793-04cd52cbf678", "athharv"],
  "Crab Masala": ["1675060852223-0d0b52a48fbb", "ihovsky"], "Prawn Curry": ["1574656133595-ac4f2d946017", "chuttersnap"],
  // Scenes for the landing page
  "A full table": ["1682862279256-b2a9e4f3d22c", "tkcymd"], "Night market": ["1589778314823-d1c2bde0a31b", "joyanto_joy"],
  "Cutting chai": ["1720875733075-fd8494df7908", "its_dilpreet"],
};

export const CREDITS = [...new Set(Object.values(PHOTOS).map(([, who]) => who))].sort();

/** "Masala Dosa (Large)" and "Masala Dosa" share a picture. */
export const baseName = (dish: string) => dish.replace(/ \(.*\)$/, "");

export function photoUrl(name: string, w: number, h: number): string | null {
  const photo = PHOTOS[baseName(name)];
  return photo ? `https://images.unsplash.com/photo-${photo[0]}?w=${w}&h=${h}&fit=crop&auto=format&q=70` : null;
}

const HINTS: [RegExp, string][] = [
  [/not spicy/, "Millet Khichdi"], [/chinese|noodle/, "Veg Hakka Noodles"], [/chicken biryani/, "Hyderabadi Chicken Biryani"], [/biryani/, "Veg Dum Biryani"], [/idli/, "Idli Sambar"], [/dosa/, "Masala Dosa"], [/dal/, "Dal Makhani"],
  [/dessert|sweet|meetha/, "Gulab Jamun"], [/street|puri/, "Pani Puri"], [/light|healthy|salad/, "Quinoa Salad"], [/quick|minutes/, "Vada Pav"],
  [/rain/, "Pav Bhaji"], [/warm/, "Kadai Paneer"], [/spicy|teekha/, "Chilli Paneer"], [/paneer/, "Paneer Butter Masala"],
];
/** A picture for a suggestion such as "Something hot and spicy for the rain". Vegetarian unless it says otherwise. */
export function photoForIdea(text: string): string {
  const low = text.toLowerCase();
  return Object.keys(PHOTOS).find((n) => low.includes(n.toLowerCase())) ?? HINTS.find(([r]) => r.test(low))?.[1] ?? "Veg Thali";
}
