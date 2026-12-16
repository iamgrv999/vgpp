# Image assets for the VGPP prototype

The prototype has two photo slots. Each slot shows a striped placeholder until a file with the exact name below is placed in `assets/img/`. The page picks it up automatically, with no code change.

Real photographs from the Department's or the State's photo archive will always look more authentic than generated ones. Use these prompts only if no suitable real photo is available. Do not generate logos or emblems (see the end of this file).

---

## 1. `hero-village-waterbody.jpg` – Home page, right side of the banner

- **Size:** 1600 × 1100 px, landscape, JPG, under 400 KB
- **Where it appears:** `index.html`, next to the title "विकसित ग्राम पंचायत योजना"
- **Prompt:**

> Documentary photograph of a rural village in Kanker district, Chhattisgarh, India, in the late afternoon. In the foreground, a rejuvenated village pond with a stone-pitched embankment and calm water reflecting the sky. In the middle ground, terraced paddy fields with low earthen bunds and a narrow WBM road. Small houses with clay-tiled roofs sit among mahua and sal trees in the background, with gentle forested hills behind. Natural warm light, slight haze, realistic colours, no people in close-up, no text, no logos, no watermark. Shot on a 35 mm lens at eye level, like a photograph taken by a government field officer for a project report. Not stylised, not illustrated, no HDR look.

- **Avoid:** saturated "postcard" colours, drone angles that look like stock imagery, people posing for the camera.

---

## 2. `login-gram-sabha.jpg` – Sign-in page, left panel

- **Size:** 1200 × 1300 px, portrait, JPG, under 400 KB
- **Where it appears:** `login.html`. The lower third is covered by a dark caption band, so keep the main subject in the upper two-thirds.
- **Prompt:**

> Documentary photograph of a Gram Sabha meeting in a village in central India. Around forty villagers, women and men of different ages, sit on durries on the ground under a large neem tree, facing a small table where the Sarpanch and the Panchayat Secretary sit with a register and printed map sheets. One woman stands and speaks, pointing to a printed map of the village. The setting is the Panchayat Bhawan courtyard with a whitewashed wall. Natural daylight, candid, realistic, slight motion in the crowd. No text, no banners with readable writing, no logos, no watermark. Looks like a real field photograph, not staged, not illustrated.

- **Avoid:** readable text on banners, faces looking at the camera, a polished "corporate" look.

---

## Do not generate these: use the official files

| Asset | Where it is used | Source |
|---|---|---|
| National Emblem of India | Header, resolution document | Already in `assets/img/emblem.png` (taken from the wireframe). Use the official artwork, and follow the State Emblem of India (Prohibition of Improper Use) Act for usage. |
| NRSC / Bhuvan logo | Header, right side | Already in `assets/img/nrsc-bhuvan.png` (taken from the wireframe). Confirm with NRSC that it may be used. |
| Department of Rural Development / VB-G RAM G logo | Not shown yet. Space can be added next to the emblem. | Ask MoRD for the official logo files (SVG or PNG). |

Generated images must not be used for official logos, emblems or seals.
