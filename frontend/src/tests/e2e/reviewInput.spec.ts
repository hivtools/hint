import {expect, test} from "./fixtures/project-page";
import {waitForAnimations} from "./utils/utils";
import {Step} from "@/app/types";
import type {Page} from "@playwright/test";

// The ANC data is only fetched when ANC testing is selected, and it takes a while. toHaveScreenshot compares as soon
// as two screenshots in a row match, so without this it compares the previous plot, which is still showing.
// Start waiting before the click so a fast response is not missed.
function waitForAncTimeSeries(page: Page) {
    return page.waitForResponse(resp => resp.url().includes("/chart-data/input-time-series/anc") && resp.status() === 200);
}

test("can view time series plot", async ({ projectPage }) => {
    const page = projectPage.page;
    await projectPage.goToStep(Step.ReviewInputs);

    // Review inputs page matches screenshot after data fetched
    await expect(page.locator("#review-loading")).toHaveCount(0, {timeout: 10000});
    await expect(page.locator("#review-inputs")).toHaveScreenshot("time-series-landing.png");

    // and we're on first page
    await expect(page.locator("#page-number-input")).toHaveValue("1");
    await expect(page.getByRole("button", { name: "Previous page" })).toBeDisabled();
    await expect(page.getByRole("button", { name: "Next page" })).toBeEnabled();

    // When I click to open next page
    await page.getByRole("button", { name: "Next page" }).click();

    // We're on page 2
    await expect(page.locator("#page-number-input")).toHaveValue("2");
    await expect(page.getByRole("button", { name: "Previous page" })).toBeEnabled();
    await expect(page.getByRole("button", { name: "Next page" })).toBeEnabled();

    // Plot has updated
    await expect(page.locator("#review-inputs")).toHaveScreenshot("time-series-page2.png", {timeout: 6000});

    // When I click to open next page
    await page.getByRole("button", { name: "Next page" }).click();

    // Paging is updated
    await expect(page.locator("#page-number-input")).toHaveValue("3");
    await expect(page.getByRole("button", { name: "Previous page" })).toBeEnabled();
    await expect(page.getByRole("button", { name: "Next page" })).toBeDisabled();

    // When I change area level to region
    await page.getByRole("button", { name: "District + Metro" }).click();
    await page.locator("a").filter({ hasText: "Region" }).click();

    // Plot has updated
    await expect(page.locator("#review-inputs")).toHaveScreenshot("time-series-region.png", {timeout: 6000})

    // Paging is hidden
    await expect(page.locator("#page-number")).toHaveCount(0);

    // When I remove selected quarter
    await page.getByRole('button', { name: 'Quarter 4' }).first().click();
    await page.locator('a').filter({ hasText: 'Quarter 4' }).click();
    await page.locator('#app').click();

    // No data message is shown
    await expect(page.locator("#review-inputs")).toHaveScreenshot("time-series-no-data.png")

    // When I change data source
    await page.getByRole("button", { name: "ART", exact: true }).click();
    const ancFetched = waitForAncTimeSeries(page);
    await page.locator("a").filter({ hasText: "ANC testing" }).click();

    // Plot has updated
    await ancFetched;
    await expect(page.locator("#review-inputs")).toHaveScreenshot("time-series-anc.png")

    // When I open expanded plot view
    await page.locator('tspan').first().click();

    // Then I can see expanded plot view
    await page.setViewportSize({width: 1920, height: 1080}) // Set viewport size to see entire dialog content
    await expect(page.locator('div:nth-child(2) > .modal-dialog > .modal-content')).toHaveScreenshot("time-series-expanded.png");

    // When I hover on legend
    const hivPosLegendLabel = page.locator('#time-series-modal div').filter({ hasText: /^ANC total HIV positive$/ })
    await hivPosLegendLabel.hover()

    // That line is highlighted in plot
    await expect(page.locator('div:nth-child(2) > .modal-dialog > .modal-content')).toHaveScreenshot("time-series-legend-highlight.png");

    // When I hover over equation
    const hivKnownPosEquation = page.locator('#equation').getByText('ANC known positive').nth(3)
    await hivKnownPosEquation.hover()

    // The line is highlighted in plot
    await expect(page.locator('div:nth-child(2) > .modal-dialog > .modal-content')).toHaveScreenshot("time-series-equation-highlight.png");

    // When I click background
    await page.locator('.modal-backdrop').first().click({position: {x: 10, y: 10}});

    // Then dialog has closed
    await expect(page.locator('div:nth-child(2) > .modal-dialog > .modal-content')).toBeHidden();

    // When I select three checkboxes and click the show selected button
    await page.locator('input:nth-child(6)').check();
    await page.locator('input:nth-child(10)').check();
    await page.locator('input:nth-child(11)').check();
    await page.getByRole('button', { name: 'Show selected' }).click();

    // Plot has updated
    await expect(page.locator("#review-inputs")).toHaveScreenshot("time-series-show-selected.png", {timeout: 6000})

    // When I click show all
    await page.getByRole('button', { name: 'Show all' }).click();

    // Plot has updated
    await expect(page.locator("#review-inputs")).toHaveScreenshot("time-series-show-all.png", {timeout: 6000})

});

test("can view input map plot", async ({ projectPage }) => {
    const page = projectPage.page;
    await projectPage.goToStep(Step.ReviewInputs);

    // Given map plot is open
    await page.getByText("Map").click();

    // Map is rendered
    await expect(page.locator("#review-loading")).toHaveCount(0, {timeout: 10000});
    await expect(page.locator(".leaflet-container")).toBeVisible();
    await expect(page.locator("#review-inputs")).toHaveScreenshot("input-map-landing.png");

    // Show base map checkbox is shown and checked by default
    await expect(page.getByRole('checkbox')).toBeVisible()
    await expect(page.getByRole('checkbox')).toBeChecked()
    await expect(page.locator(".leaflet-tile-container")).toHaveCount(1);

    // When I uncheck show base map checkbox
    await page.getByRole('checkbox').uncheck();

    // Updated map is shown without base map
    await expect(page.getByRole('checkbox')).not.toBeChecked()
    await expect(page.locator(".leaflet-tile-container")).toHaveCount(0);

    // When I recheck show base map checkbox
    await page.getByRole('checkbox').check();
    
    // Updated map is shown with base map
    await expect(page.getByRole('checkbox')).toBeChecked()
    await expect(page.locator(".leaflet-tile-container")).toHaveCount(1);

    // When I change indicator
    await page.getByRole("button", { name: "HIV prevalence" }).click();
    await page.locator("a").filter({ hasText: "Viral load suppression" }).click();

    // Updated map is rendered
    await expect(page.locator("#review-inputs")).toHaveScreenshot("input-map-vls.png");

    // When I open data source menu
    await page.getByRole("button", { name: "Household survey" }).click();

    // All data sources are shown
    await expect(page.locator("a").filter({ hasText: "Household survey" })).toBeVisible();
    await expect(page.locator("a").filter({ hasText: /^ART$/ })).toBeVisible();
    await expect(page.locator("a").filter({ hasText: "ANC testing" })).toBeVisible();

    // When I select ANC testing
    const ancFetched = waitForAncTimeSeries(page);
    await page.locator("a").filter({ hasText: "ANC testing" }).click();

    // Updated map is rendered
    await ancFetched;
    await expect(page.locator("#review-inputs")).toHaveScreenshot("input-map-anc.png");

    // When I select a sub-region of the map
    await page.getByRole("button", { name: "Malawi - Demo" }).first().click();
    await page.locator("a").filter({ hasText: "Malawi - Demo" }).locator('[data-name="chevron-right"]').click();
    await page.locator("a").filter({ hasText: "Northern" }).first().click();
    // wait for animation here or otherwise debouncing of map bounds update can mean 2nd animation doesn't run
    // because it is clicked too quickly by playwright
    await waitForAnimations(page.locator("#review-inputs"));
    await page.locator("a").filter({ hasText: /^Central$/ }).click();

    // Updated map is shown
    await expect(page.locator("#review-inputs")).toHaveScreenshot("input-map-southern.png");

    // When I click to adjust scale
    await page.getByRole('link', { name: 'Adjust scale' }).click();

    // Adjust scale menu is shown
    await expect(page.getByText('Filtered datasetDefaultCustomMinMax')).toBeVisible();
    await expect(page.getByLabel('Min')).toBeDisabled();
    await expect(page.getByLabel('Max')).toBeDisabled();

    // When I change the scale to custom
    await page.getByText('Custom').click();

    // Then adjust scale boxes are enabled
    await expect(page.getByLabel('Min')).toBeEnabled();
    await expect(page.getByLabel('Max')).toBeEnabled();

    // When I set a custom scale and click off
    await page.getByLabel('Max').fill('0.1');
    await page.getByLabel('Min').click();

    // Then plot colours have been updated
    await expect(page.locator("#review-inputs")).toHaveScreenshot("input-map-custom-scale.png");
});

test("can view input comparison barchart", async ({ projectPage }) => {
    const page = projectPage.page;
    await projectPage.goToStep(Step.ReviewInputs);

    // Given map plot is open
    await page.getByText("Comparison barchart").click();

    // Comparison barchart is rendered
    await expect(page.locator("#review-loading")).toHaveCount(0, {timeout: 10000});
    await expect(page.locator("canvas")).toBeVisible();
    await expect(page.locator("#review-inputs")).toHaveScreenshot("input-comparison-landing.png");

    // When I change plot type
    await page.getByRole('button', { name: 'Both ART' }).click();
    await page.locator('a').filter({ hasText: 'ANC known positive' }).click();

    // and hover over bar
    await page.locator('canvas').click({
        position: {
            x: 754,
            y: 286
        }
    });

    // Tooltip is shown
    await expect(page.locator("#review-inputs")).toHaveScreenshot("input-comparison-tooltip.png");
});

test("can view input comparison table", async ({ projectPage }) => {
    const page = projectPage.page;
    await projectPage.goToStep(Step.ReviewInputs);

    // Given map plot is open
    await page.getByText("Comparison table").click();

    // Comparison table is rendered
    await expect(page.locator("#review-loading")).toHaveCount(0, {timeout: 10000});
    await expect(page.locator(".ag-root")).toBeVisible();
    await expect(page.locator("#review-inputs")).toHaveScreenshot("input-comparison-table-landing.png");

    // When I change indicator
    await page.getByRole('button', { name: 'Number on ART' }).click();
    await page.locator('a').filter({ hasText: 'ANC clients' }).click();

    // Table has been updated
    await expect(page.locator("#review-inputs")).toHaveScreenshot("input-comparison-table-anc.png");

    // When I open the barchart and come back to the table
    await page.getByText("Comparison barchart").click();
    await expect(page.locator("canvas")).toBeVisible();
    await page.getByText("Comparison table").click();
    await expect(page.locator(".ag-root")).toBeVisible();

    // Then the columns still reach the right edge of the table
    const columnsEndAtTheEdge = () => page.evaluate(() => {
        const cells = Array.from(document.querySelectorAll(".ag-header-cell"));
        const lastColumnEnd = Math.max(...cells.map(cell => cell.getBoundingClientRect().right));
        const tableEnd = document.querySelector(".ag-grid-viewport")!.getBoundingClientRect().right;
        return lastColumnEnd >= tableEnd - 2;
    });
    await expect.poll(columnsEndAtTheEdge).toBe(true);
});

test("can view population pyramid chart", async ({ projectPage }) => {
    // NOTE: We need to give time for the animation to settle before expecting screenshots to match.
    // A 500 ms delay seems to be sufficient.

    const page = projectPage.page;
    await projectPage.goToStep(Step.ReviewInputs);

    // Given map plot is open
    await page.getByText("Population").click();

    // Population pyramid grid is rendered
    await expect(page.locator("#review-loading")).toHaveCount(0, {timeout: 10_000});
    await expect(page.locator('.chart-grid')).toBeVisible();
    // eslint-disable-next-line playwright/no-wait-for-timeout -- the plot must finish its animation before the screenshot
    await page.waitForTimeout(500);
    await expect(page.locator("#review-inputs")).toHaveScreenshot("population-landing.png");

    // When I change indicator
    await page.getByRole('button', { name: 'Population' }).click();
    await page.locator('a').filter({ hasText: 'Population proportion' }).click();

    // Population pyramid grid has been updated
    // eslint-disable-next-line playwright/no-wait-for-timeout -- the plot must finish its animation before the screenshot
    await page.waitForTimeout(500);
    await expect(page.locator("#review-inputs")).toHaveScreenshot("population-proportion.png");

    // When I change area level filter
    await page.getByRole('button', { name: 'District + Metro' }).click();
    await page.locator('a').filter({ hasText: 'Region' }).click();

    // Population pyramid grid has been updated
    // eslint-disable-next-line playwright/no-wait-for-timeout -- the plot must finish its animation before the screenshot
    await page.waitForTimeout(500);
    await expect(page.locator("#review-inputs")).toHaveScreenshot("population-proportion-aggregated.png");
});
