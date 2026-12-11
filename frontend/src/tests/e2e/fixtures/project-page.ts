import type {Locator, Page} from '@playwright/test';
import {test as base, expect} from './worker-login';
import {generateId} from "zoo-ids";
import type {Step} from "@/app/types";
import {uploadAllTestFiles} from "../utils/uploadUtils";
import {setValidModelOptions} from "../utils/modelOptionsUtils";
import {calibrateModel, fitModel} from "../utils/utils";

class ProjectPage {
    private readonly projectNames: string[];
    private readonly deletedProjectNames: string[];

    constructor(public readonly page: Page) {
        this.projectNames = [];
        this.deletedProjectNames = [];
    };

    async createProject(prefix: string = "") {
        await this.goToProjectPage();
        const projectName = `${prefix}${generateId(Math.random())}`;
        await this.page.getByRole('button', { name: 'New', exact: true }).click();
        await this.page.getByRole('button', { name: 'Create project' }).click();
        await this.page.getByRole('textbox', { name: 'Project name' }).click();
        await this.page.getByRole('textbox', { name: 'Project name' }).fill(projectName);
        await this.page.getByRole('button', { name: 'Create project' }).click();
        this.projectNames.push(projectName);
        return projectName;
    };

    async deleteProject(projectName: string) {
        await this.goToProjectPage();
        const projRow = this.findProjectByName(projectName);
        await projRow.locator('.delete-cell button').click();
        await this.page.getByRole('button', { name: 'OK' }).click();
        // Wait for the delete to finish. Tests in a worker share a session, and the server only clears the
        // session's current project once the delete has gone through. Otherwise the next test can open
        // "/" and land in this project instead of on the projects page.
        await expect(projRow).toHaveCount(0);
        this.deletedProjectNames.push(projectName);
    };

    async deleteAllProjects() {
        for (const projectName of this.projectNames) {
            if (!this.deletedProjectNames.includes(projectName)) {
                await this.deleteProject(projectName);
            }
        }
    };

    findProjectByName(projectName: string): Locator {
        return this.page.locator(`#projects-table .row:has(.name-cell:has-text("${projectName}"))`).nth(0);
    };

    async goToProjectPage() {
        const projectsHeading = this.page.getByRole('heading', { name: 'Projects', exact: true });
        const count = await projectsHeading.count();

        if (count === 0) {
            await this.page.getByRole('link', { name: 'Projects' }).click();
            // The page fetches the projects when it opens, and shows a spinner in place of its content until they
            // come. Wait for them, or the next step can act on content (such as the new project menu) that is then
            // taken away and made again, losing what was done to it.
            await expect(this.page.locator("#projects-content")).toBeVisible();
        }
    };

    async goToStep(step: Step) {
        let continueButton: Locator
        const goToInputsUpload = async () => this.createProject();
        const goToReviewInputs = async () => {
            await uploadAllTestFiles(this.page);
            continueButton = this.page.locator("#continue").nth(0);
            await continueButton.click();
        };
        const goToModelOptions = async () => {
            await continueButton.click();
        };
        const goToFitModel = async () => {
            await setValidModelOptions(this.page);
            await continueButton.click();
        };
        const goToCalibrate = async () => {
            await fitModel(this.page);
            await continueButton.click();
        };
        const goToReviewOutput = async () => {
            await calibrateModel(this.page);
            await continueButton.click();
        };
        const goToSaveResults = async () => {};
        const steps = [
            goToInputsUpload,
            goToReviewInputs,
            goToModelOptions,
            goToFitModel,
            goToCalibrate,
            goToReviewOutput,
            goToSaveResults
        ]
        for (let i = 1; i <= step; i++) {
            await steps[i - 1]();
        }
    }
}

export const test = base.extend<{ projectPage: ProjectPage }>({
    projectPage: async ({ page }, use) => {
        const projectPage = new ProjectPage(page);
        await projectPage.page.goto("/");
        await use(projectPage);
        // Close modal by clicking background, if it is visible
        const modalBackdrop = page.locator('.modal-backdrop');
        if (await modalBackdrop.isVisible()) {
            await page.locator('.modal-backdrop').first().click({position: {x: 10, y: 10}});
        }
        await projectPage.deleteAllProjects();
    },
});
export { expect } from '@playwright/test';
