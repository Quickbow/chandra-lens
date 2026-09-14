# Chandra Lens

Chandra Lens is a demo-ready React + TypeScript research prototype for cross-mission lunar image correspondence. It is designed around the idea of reverse image search for the Moon: the same terrain, found across different resolutions, illumination conditions, and imaging modalities.

## Run locally

```bash
npm install
npm run dev
```

Use `npm run build` for a production build. The mock service layer in `src/api` can be replaced with a FastAPI client by setting `VITE_API_BASE_URL`.

## Mission data sources

The mission explorer links directly to the authoritative archives:

- **Chandrayaan-2 OHRC, TMC-2, and IIRS:** [ISRO/ISS​​DC CHMAP Browse](https://chmapbrowse.issdc.gov.in/). ISRO requires registration and login before imaging payload downloads.
- **LRO NAC:** [LROC image downloads](https://lroc.im-ldi.com/images/downloads/) and [LROC QuickMap](https://quickmap.lroc.im-ldi.com/).
- **SELENE/Kaguya Terrain Camera:** [JAXA DARTS Kaguya archive](https://darts.isas.jaxa.jp/en/missions/kaguya/). The [USGS Astrogeology SELENE search](https://astrogeology.usgs.gov/search?project=SELENE) is useful for analysis-ready derived products.

The browser prototype keeps its bundled thumbnails and correspondence scores simulated so it works offline. A production integration should use a backend service to authenticate against permitted archives, query by lunar coordinates, retrieve products, and run calibrated matching; credentials and archive tokens must not be exposed in Vite client code.

> Demonstration imagery and AI metrics are simulated for this prototype. Production use should connect validated ISRO, NASA, and JAXA datasets and calibrated model inference.
