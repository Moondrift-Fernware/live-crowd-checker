# Hush Hour

**Know the queue before you go.** Hush Hour shows how busy the checkout is likely to be at neighbourhood supermarkets in Singapore, so you can pick a quieter store or a quieter time. It was first called Live Crowd Checker.

**Open it on your phone:** https://moondrift-fernware.github.io/live-crowd-checker/
For a full-screen app feel, use "Add to Home Screen" from the browser menu.

A school innovation project (Ngee Ann Polytechnic, Innovation Made Possible).

## What it does

- **Likely wait at 550+ supermarkets**, shown as quiet, moderate or busy, with the reason (for example "Usually busy at this hour · Light rain nearby").
- **Updated every 15 minutes** from free public data (see below). Every number is labelled "Estimate".
- **Map near you.** It asks for your location only when you open the map, and the location never leaves your phone. You can pick an area instead.
- **How full it gets today**, hour by hour, and the quietest time to go.
- **Quiet alerts** for stores you save.
- **Easy to read for everyone:** English, 中文, Bahasa Melayu and தமிழ், bigger text, high contrast, colour-blind friendly shapes, read aloud and a simple view. You can also change the app colour.
- **Staff side (demo):** a store screen where staff see the queue building and tap when they open a counter. The demo store's wait comes from open counters, not the estimate.

## Where the estimate comes from

| Signal | Source |
|---|---|
| Usual busy hours near each store | LTA DataMall: bus stop passenger volume (tap-outs by hour) |
| Packed buses arriving nearby | LTA DataMall: bus arrival |
| How many HDB flats are within 400 m | HDB Property Information, data.gov.sg + OpenStreetMap addresses |
| Cars arriving at nearby carparks | HDB carpark availability, data.gov.sg |
| Rain now and thundery showers | NEA via data.gov.sg |
| Public holidays and their eves | MOM via data.gov.sg; size of the effect from Google's 2022 Community Mobility Report |

It is a forecast from how people move around each store, not a count of the actual queue. The wait ranges per level are starting values that will be checked against queue times we time ourselves. How it works, and how to run it: [`pipeline/README.md`](pipeline/README.md).

## Privacy

No cameras, no accounts, no tracking. Your location, saved stores and settings stay on your own phone.

## Credits

- Store locations and map data © OpenStreetMap contributors (ODbL). Map tiles: Protomaps.
- Contains information from data.gov.sg (HDB, NEA, MOM) under the Singapore Open Data Licence, and from LTA DataMall.
- Google COVID-19 Community Mobility Reports.
- Built with Framework7 and MapLibre GL. Icons: Framework7 Icons; 3D icons on the accessibility page: Microsoft Fluent Emoji (MIT).
