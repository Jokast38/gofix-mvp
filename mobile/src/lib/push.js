// Mobile push notifications: explained to the user first (PushPrompt), then the system permission, then the device
// token is sent to the API, which pushes the same alerts as the in-app notifications (new message, appointment...).
import { Linking, Platform } from "react-native";
import Constants from "expo-constants";
import * as Device from "expo-device";
import { userService } from "@/api/services";
import { secure } from "@/api/storage";

const TOKEN_KEY = "gofix_push_token";
const ASKED_KEY = "gofix_push_asked";

// Loaded lazily and guarded: Expo Go on Android has no remote push (the module only logs errors there, and after a
// reload it can throw "ExpoContext ... is closed" at import time). Without it the app runs normally, minus push.
function loadNotifications() {
  if (Platform.OS === "web") return null;
  if (Platform.OS === "android" && Constants.executionEnvironment === "storeClient") return null;
  try {
    const mod = require("expo-notifications");
    mod.setNotificationHandler({
      handleNotification: async () => ({ shouldShowBanner: true, shouldShowList: true, shouldPlaySound: true, shouldSetBadge: false }),
    });
    return mod;
  } catch {
    return null;
  }
}
const Notifications = loadNotifications();

/** Push needs a real phone (not the web preview, not a simulator) and a build that includes push. */
export const pushSupported = () => Boolean(Notifications) && Device.isDevice;

export async function pushStatus() {
  if (!pushSupported()) return "unsupported";
  return (await Notifications.getPermissionsAsync()).status; // "granted" | "denied" | "undetermined"
}

export const wasAsked = async () => Boolean(await secure.get(ASKED_KEY));
export const markAsked = () => secure.set(ASKED_KEY, "1");

/** Android 13+: the channel must exist before the permission request, or the system prompt does not appear. */
async function ensureChannel() {
  if (Platform.OS !== "android") return;
  await Notifications.setNotificationChannelAsync("default", { name: "GoFix", importance: Notifications.AndroidImportance.HIGH, vibrationPattern: [0, 200, 120, 200] });
}

async function registerToken() {
  await ensureChannel();
  const projectId = Constants.expoConfig?.extra?.eas?.projectId ?? Constants.easConfig?.projectId;
  // SERVICE_NOT_AVAILABLE: Google's push service could not be reached (network, VPN / private DNS, Play services):
  // often temporary, so it is retried a few times before giving up.
  let token;
  for (let attempt = 0; ; attempt += 1) {
    try {
      ({ data: token } = await Notifications.getExpoPushTokenAsync(projectId ? { projectId } : undefined));
      break;
    } catch (err) {
      if (attempt >= 2 || !String(err?.message || err).includes("SERVICE_NOT_AVAILABLE")) throw err;
      await new Promise((ok) => setTimeout(ok, 2000 * (attempt + 1)));
    }
  }
  await userService.addPushToken(token, Platform.OS);
  await secure.set(TOKEN_KEY, token);
  return token;
}

/** Asks the system permission (after our own explanation) and registers this device. */
export async function enablePush() {
  if (!pushSupported()) return { status: "unsupported" };
  await markAsked();
  await ensureChannel();
  let { status, canAskAgain } = await Notifications.getPermissionsAsync();
  if (status !== "granted" && canAskAgain) ({ status } = await Notifications.requestPermissionsAsync());
  if (status !== "granted") return { status, canAskAgain };
  try {
    return { status, token: await registerToken() };
  } catch (err) {
    // Expo Go cannot receive remote pushes on Android, and a production build needs the EAS project id:
    // permission is kept, the token will be registered by a real build.
    return { status, error: String(err?.message || err) };
  }
}

/** Silent refresh at sign-in when the permission was already granted (reinstall, new account on the same phone). */
export async function syncPushToken() {
  if ((await pushStatus()) !== "granted") return;
  try { await registerToken(); } catch { /* see enablePush */ }
}

/** Sign-out: this phone stops receiving the previous account's notifications. */
export async function unregisterPush() {
  const token = await secure.get(TOKEN_KEY);
  if (!token) return;
  try { await userService.removePushToken(token); } catch { /* offline: the server drops dead tokens itself */ }
  await secure.del(TOKEN_KEY);
}

export const openSystemSettings = () => Linking.openSettings();

/** Server links are web paths: map the few that differ in the app. */
export function appRoute(link) {
  if (!link || typeof link !== "string" || !link.startsWith("/")) return "/notifications";
  if (link.startsWith("/account/billing")) return "/billing";
  if (link.startsWith("/admin")) return "/notifications";
  return link;
}

export { Notifications };
