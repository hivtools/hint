import {test, expect} from "./fixtures/project-page";
import {getActiveStep} from "./utils/stepperUtils";
import {Step} from "@/app/types";
import {generateId} from "zoo-ids";

test("a project loads again from the output zip it was saved as", async ({projectPage}) => {
    // It fits and calibrates a model, prepares the output zip and loads it again: more than one test's time
    test.slow();
    const {page} = projectPage;

    // Given a calibrated project, and the output zip of it
    await projectPage.goToStep(Step.SaveResults);
    await page.locator("#continue").nth(0).click();
    const downloadButton = page.locator("#Spectrum-download button");
    await expect(downloadButton).toBeEnabled({timeout: 60_000});
    const download = page.waitForEvent("download");
    await downloadButton.click();
    const outputZip = await (await download).path();

    // When I load the zip as a new project
    await projectPage.goToProjectPage();
    await page.locator("#upload-zip").setInputFiles(outputZip);
    const loadedName = `loaded-${generateId(Math.random())}`;
    await page.locator("#project-name-input").fill(loadedName);
    await page.locator("#confirm-load-project").click();

    // Then the project opens on the outputs of the one it was saved from, with its input files
    await expect(page.locator("#load-error-error")).toHaveCount(0);
    await expect.poll(() => getActiveStep(page), {timeout: 20_000}).toBe(Step.ReviewOutput);
    await page.getByRole("button", {name: "1", exact: true}).click();
    await expect(page.getByText("Malawi2024.PJNZ")).toBeVisible();
    await expect(page.getByText("malawi.geojson")).toBeVisible();

    await projectPage.deleteProject(loadedName);
});
