// Dynamic part of the app config (the rest lives in app.json).
// Android push needs Firebase's google-services.json. It is not committed:
//  - EAS builds: file environment variable GOOGLE_SERVICES_JSON (see docs/push-setup.md),
//  - local builds: ./google-services.json next to this file (ignored by git).
// Without either, the app builds normally, only Android push is unavailable.
const fs = require("fs");
const path = require("path");

module.exports = ({ config }) => {
  const local = path.join(__dirname, "google-services.json");
  const googleServicesFile = process.env.GOOGLE_SERVICES_JSON || (fs.existsSync(local) ? "./google-services.json" : undefined);
  return {
    ...config,
    android: { ...config.android, ...(googleServicesFile && { googleServicesFile }) },
  };
};
