import { config } from "@shared/config.js";
import { buildApp } from "./app.js";
import { closeDatabase, initDatabase } from "./db.js";

initDatabase(config.INBOX_AGENT_DB_PATH);
const app = buildApp(undefined, true);
app.addHook("onClose", async () => closeDatabase());
await app.listen({ port: config.INBOX_AGENT_PORT, host: "127.0.0.1" });
