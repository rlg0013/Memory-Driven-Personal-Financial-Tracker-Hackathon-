import { defineConfig, loadEnv } from "vite";
import { fileURLToPath } from "node:url";

export default defineConfig(({ mode }) => {
    const root = fileURLToPath(new URL("../", import.meta.url));
    const env = loadEnv(mode, root, "CATMONEY_PORT");
    const target = `http://127.0.0.1:${env.CATMONEY_PORT || "8080"}`;
    return {
        base: "./",
        server: {
            proxy: {
                "^/(health|summary|patterns|search|memory-graph|overspending|goal|chat|sms|transactions)(/|$|[?])": target,
            },
        },
    };
});
