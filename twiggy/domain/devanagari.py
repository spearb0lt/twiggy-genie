"""Hindi script to the Hinglish spelling the parser reads: "मूंगफली नहीं" becomes "mungfali nahi".

Only words that matter to an order are listed; anything else is left as it was. Putting this in front
of the parser means an allergy typed in Hindi is enforced by the same code as one typed in English.
"""

import re
import unicodedata

_WORDS = """
मसाला masala|डोसा dosa|दोसा dosa|मैसूर mysore|इडली idli|सांभर sambar|वडा vada|मेदु medu|उपमा upma|रवा rava|नींबू lemon|लेमन lemon
चावल rice|राइस rice|जीरा jeera|दाल dal|मखनी makhani|पनीर paneer|बटर butter|कढाई kadai|कडाही kadai|कडाई kadai|टिक्का tikka|छोले chole|भटूरे bhature|भटूरा bhature
आलू aloo|पराठा paratha|परांठा paratha|पराठे paratha|बिरयानी biryani|बिरियानी biryani|हैदराबादी hyderabadi|वेज veg|दम dum|खिचडी khichdi|थाली thali|सलाद salad
पानी pani|पानीपूरी pani|गोलगप्पे golgappa|गोलगप्पा golgappa|पूरी puri|पुरी puri|भेल bhel|भेलपूरी bhel|पाव pav|भाजी bhaji|दाबेली dabeli|चाट chaat|रोल roll|काठी kathi
नूडल्स noodles|हक्का hakka|मंचूरियन manchurian|चिली chilli|शेजवान schezwan|फ्राइड fried
गुलाब gulab|जामुन jamun|रसमलाई rasmalai|चिक्की chikki|ब्राउनी brownie|कस्टर्ड custard|मिठाई mithai|मीठा meetha|मीठे meetha
चिकन chicken|मुर्गा chicken|मटन mutton|मछली fish|फिश fish|झींगा prawn|प्रॉन prawn|केकडा crab|करी curry|अंडा egg|अंडे egg|अंडों egg|एग egg
मूंगफली mungfali|मूंगफलियां mungfali|दूध milk|डेयरी dairy|ग्लूटेन gluten|गेहूं gluten|सोया soy|काजू cashew|बादाम almond
एलर्जी allergy|एलर्जिक allergic|बिना bina|बगैर bina|नहीं nahi|नही nahi|मत mat
जैन jain|शाकाहारी shakahari|कुछ kuch|खाना khana|भूख bhook|नाश्ता nashta|हल्का halka|तीखा teekha|तीखी teekhi|तीखे teekha|मिर्ची mirchi|मिर्च mirchi|चटपटा chatpata|कम kam|ज्यादा zyada
रुपये rupaye|रुपए rupaye|रुपया rupaye|के ke|से se|में mein|अंदर andar|भीतर andar|तक tak|आधे aadhe|आधा aadhe|घंटे ghante|घंटा ghanta|मिनट minute|जल्दी jaldi
एक ek|दो do|तीन teen|चार char|पांच paanch|प्लेट plate|लोगों logon|लोग log|और aur|या ya|चाहिए chahiye|कर kar|हटा hata|हटाओ hata|बदल badal|बदलो badal|वही wahi|कहां kahan|कैंसल cancel|कैंसिल cancel|रद्द cancel|ऑर्डर order|आर्डर order
"""


def _plain(word: str) -> str:
    """Spelling variants that people mix freely: nukta (ड़/ड) and chandrabindu (ँ/ं)."""
    return unicodedata.normalize("NFD", word).replace("\u093c", "").replace("\u0901", "\u0902")


_TO_HINGLISH = {_plain(hindi): roman for hindi, roman in (pair.split() for pair in re.split(r"[|\n]", _WORDS.strip()))}


def to_hinglish(text: str) -> str:
    return re.sub(r"[\u0900-\u0963\u0970-\u097f]+", lambda m: _TO_HINGLISH.get(_plain(m[0]), m[0]), text)
