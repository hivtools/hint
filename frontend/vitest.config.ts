import {fileURLToPath} from "node:url";
import {configDefaults, defineConfig, mergeConfig} from "vitest/config";
import viteConfig from "./vite.config.ts";

// Three projects: the unit tests, the integration tests (they need the dev stack) and the ADR integration tests (they
// call the real dev ADR). Each npm script runs one of them with --project. With no --project, vitest runs all three.
// The settings in "test" apply to each project ("extends: true"). Arrays add up: the integration projects also run
// ./src/tests/setup.ts, before their own setup file.

// vite.config.ts exports a function (the config depends on the command), so this config is a function too.
export default defineConfig(configEnv => mergeConfig(
    viteConfig(configEnv),
    defineConfig({
        test: {
            environment: "jsdom",
            globals: true,
            maxConcurrency: 4,
            setupFiles: ["./src/tests/setup.ts"],
            root: fileURLToPath(new URL("./", import.meta.url)),
            // Vitest reads the coverage settings here only, not in a project. The npm scripts set the folder.
            coverage: {
                provider: "v8",
                include: ["src/app"]
            },
            environmentOptions: {
                jsdom: {
                    url: "http://localhost"
                }
            },
            projects: [
                {
                    extends: true,
                    test: {
                        name: "unit",
                        exclude: [...configDefaults.exclude, "src/tests/e2e/**"]
                    }
                },
                {
                    extends: true,
                    test: {
                        name: "integration",
                        include: ["**/*.itest.ts"],
                        exclude: [...configDefaults.exclude, "**/adr-dataset.itest.ts"],
                        testTimeout: 6000,
                        setupFiles: ["./src/tests/setup.integration.ts"],
                        globalSetup: ["./src/tests/integration/globalSetup.ts"]
                    }
                },
                {
                    extends: true,
                    test: {
                        name: "adr-integration",
                        include: ["**/adr-dataset.itest.ts"],
                        testTimeout: 120000,
                        setupFiles: ["./src/tests/setup.integration.ts"]
                    }
                }
            ]
        }
    })
));
