import {actions as baselineActions} from "../../app/store/baseline/actions";
import {actions as surveyAndProgramActions} from "../../app/store/surveyAndProgram/actions";
import {login, openVersion, rootState} from "./integrationTest";
import {BaselineMutation} from "../../app/store/baseline/mutations";
import {actions as adrActions} from "../../app/store/adr/actions";
import {actions as adrUploadActions} from "../../app/store/adrUpload/actions";
import {SurveyAndProgramMutation} from "../../app/store/surveyAndProgram/mutations";
import {getFormData} from "./helpers";
import {ADRMutation} from "../../app/store/adr/mutations";
import type {UploadFile} from "../../app/types";
import {AdrDatasetType} from "../../app/store/adr/adr";
import axios from "axios";
import {integrationAppUrl} from "../integrationAppUrl";

// The input files are imported from this public dataset on the dev ADR, which has one of each. The API only downloads
// links that lead to ADR, so the files cannot come from anywhere else.
const IMPORT_DATASET = "antarctica-country-estimates-2024-1";
const importDataset = {id: "", resources: {} as Record<string, {id: string, url: string}>};
const resourceTypes = {
    pjnz: "inputs-unaids-spectrum-file",
    shape: "inputs-unaids-geographic",
    population: "inputs-unaids-population",
    survey: "inputs-unaids-survey",
    programme: "inputs-unaids-art",
    anc: "inputs-unaids-anc"
};
type InputType = keyof typeof resourceTypes;
const importLink = (type: InputType) => importDataset.resources[type].url;
const importedFilename = (type: InputType) => importLink(type).split("/").pop();

// this suite tests all endpoints that talk to the ADR
// we put them in a suite of their own so that we can run
// them as a separate CI step and easily spot when test failures
// are related to ADR flakiness
describe("ADR dataset-related actions", () => {
    const schemas = {
        baseUrl: "adr.com",
        pjnz: "pjnz",
        population: "pop",
        shape: "shape",
        survey: "survey",
    };

    beforeAll(async () => {
        // The dev stack calls ADR with its HINT_ADR_API_KEY (the dev login has no Auth0 token): CI sets it to the
        // ADR_TEST_KEY secret, an API token of the test user on the dev ADR
        await login();
        await openVersion();

        const commit = vi.fn();
        const dispatch = vi.fn();

        const formData = getFormData("malawi.geojson");
        await baselineActions.uploadShape({commit, dispatch, rootState} as any, formData);

        const state = {country: "Malawi"} as any;
        const pjnzFormData = getFormData("Malawi2024.PJNZ");
        await baselineActions.uploadPJNZ({commit, state, dispatch, rootState} as any, pjnzFormData);

        const dataset = (await axios.get(`${integrationAppUrl}/adr/datasets/${IMPORT_DATASET}`)).data.data;
        importDataset.id = dataset.id;
        for (const [type, resourceType] of Object.entries(resourceTypes)) {
            const resource = dataset.resources.find((r: any) => r.resource_type === resourceType);
            importDataset.resources[type] = {id: resource.id, url: resource.url};
        }
    });

    it("can fetch ADR datasets", async () => {
        const commit = vi.fn();
        await adrActions.getDatasets({commit, rootState} as any, AdrDatasetType.Input);

        expect(commit.mock.calls[0][0]["type"]).toBe(ADRMutation.SetFetchingDatasets);
        expect(commit.mock.calls[0][0]["payload"]).toStrictEqual({data: true, datasetType: "input"});

        expect(commit.mock.calls[1][0]["type"]).toBe(ADRMutation.SetADRError);
        expect(commit.mock.calls[1][0]["payload"]).toStrictEqual({data: null, datasetType: "input"});

        expect(commit.mock.calls[2][0]["type"]).toBe(ADRMutation.SetDatasets);
        expect(Array.isArray(commit.mock.calls[2][0]["payload"]["data"])).toBe(true);

        expect(commit.mock.calls[3][0]["type"]).toBe(ADRMutation.SetFetchingDatasets);
        expect(commit.mock.calls[3][0]["payload"]).toStrictEqual({data: false, datasetType: "input"});
    });

    it("can get dataset", async () => {
        const commit = vi.fn();
        const dispatch = vi.fn();
        const rootStateWithSchemas = {
            ...rootState,
            adr: { schemas }
        };

        await adrActions.getDatasets({commit, rootState} as any, AdrDatasetType.Input);
        expect(commit.mock.calls[0][0]).toStrictEqual({
            type: ADRMutation.SetFetchingDatasets, payload: {
                data: true,
                datasetType: "input"
            }
        });

        expect(commit.mock.calls[1][0]["type"]).toBe(ADRMutation.SetADRError);
        expect(commit.mock.calls[1][0]["payload"]).toStrictEqual({data: null, datasetType: "input"});

        expect(commit.mock.calls[2][0].type).toStrictEqual(ADRMutation.SetDatasets);
        const datasetId = commit.mock.calls[2][0]["payload"]["data"][0].id;
        const state = {selectedDataset: {id: datasetId}};
        expect(commit.mock.calls[3][0]).toStrictEqual({
            type: ADRMutation.SetFetchingDatasets, payload: {
                data: false,
                datasetType: "input"
            }
        });

        await baselineActions.refreshDatasetMetadata({commit, state, dispatch, rootState: rootStateWithSchemas} as any);
        expect(commit.mock.calls[4][0]).toBe(BaselineMutation.UpdateDatasetResources);
    });

    it("can get releases", async () => {
        const commit = vi.fn();

        await adrActions.getDatasets({commit, rootState} as any, AdrDatasetType.Input);

        vi.resetAllMocks();

        await adrActions.getReleases({commit, rootState} as any, {id: "antarctica-country-estimates-2022-1", datasetType: AdrDatasetType.Input});
        expect(commit.mock.calls[0][0].type).toBe(ADRMutation.SetReleases)
        expect(commit.mock.calls[0][0].payload.datasetType).toBe(AdrDatasetType.Input);
        expect(commit.mock.calls[0][0].payload.data.length).toBeGreaterThan(0);
        expect(commit.mock.calls[0][0].payload.data[0].name).toBeTruthy();
        expect(commit.mock.calls[0][0].payload.data[0].id).toBeTruthy();
    });

    it("can get userCanUpload when selected dataset organisation is set", async () => {
        const commit = vi.fn();

        // 1. get datasets
        await adrActions.getDatasets({commit, rootState} as any, AdrDatasetType.Input);

        // 2. select a naomi dev dataset
        expect(commit.mock.calls[2][0].type).toStrictEqual(ADRMutation.SetDatasets);
        const datasets = commit.mock.calls[2][0]["payload"]["data"];
        const dataset = datasets.find((dataset: any) => dataset.organization.name === "naomi-development-team");
        expect(dataset).not.toBeUndefined();

        // 3. check can upload
        commit.mockClear();
        const root = {
            ...rootState,
            baseline: {
                selectedDataset: {
                    id: dataset.id,
                    organization: {id: dataset.organization.id}
                }
            }
        };
        const adr = { schemas, datasets }; //include datasets in adr state
        await adrActions.getUserCanUpload({commit, rootState: root, state: adr} as any);
        expect(commit.mock.calls[0][0].type).toBe(ADRMutation.SetUserCanUpload);
        expect(commit.mock.calls[0][0].payload).toBe(true);
    });

    it("can get dataset details on get userCanUpload when selected dataset organisation is not set", async () => {
        const commit = vi.fn().mockImplementation((mutation, payload) => {
            if (mutation === "baseline/SetDataset") {
                root.baseline.selectedDataset = payload
            }
        });

        // 1. get datasets
        await adrActions.getDatasets({commit, rootState} as any, AdrDatasetType.Input);

        // 2. select a naomi dev dataset
        expect(commit.mock.calls[2][0].type).toStrictEqual(ADRMutation.SetDatasets);
        const datasets = commit.mock.calls[2][0]["payload"]["data"];
        const dataset = datasets.find((dataset: any) => dataset.organization.name === "naomi-development-team");
        expect(dataset).not.toBeNull()

        // 3. update dataset's organisation
        const root = {
            ...rootState,
            baseline: {
                selectedDataset: {
                    id: dataset.id
                }
            }
        };

        // 4. check can upload
        commit.mockClear();
        const dispatch = vi.fn().mockImplementation((type, payload) => {
            if (type === "getDataset") {
                root.baseline.selectedDataset = {
                    id: payload.id,
                    organization: {
                        id: dataset.organization.id
                    }
                } as any
            }
        });
        await adrActions.getUserCanUpload({commit, rootState: root, state: {schemas}, dispatch} as any);
        expect(commit.mock.calls[0][0].type).toBe(ADRMutation.SetUserCanUpload);
        expect(commit.mock.calls[0][0].payload).toBe(true);
    });

    it("can import PJNZ file", async () => {
        const commit = vi.fn();
        const dispatch = vi.fn();

        const state = await getSelectedDatasetState()

        await baselineActions.importPJNZ({commit, state, dispatch, rootState} as any,
            importLink("pjnz"));

        // calls 1-3 are reviewInput ClearDataset/ClearInputComparison commits
        expect(commit.mock.calls[4][0]["type"]).toBe(BaselineMutation.PJNZUpdated);
        expect(commit.mock.calls[4][0]["payload"]["filename"])
            .toBe(importedFilename("pjnz"));
    }, 10000);

    it("can import shape file", async () => {
        const commit = vi.fn();
        const dispatch = vi.fn();

        const state = await getSelectedDatasetState()

        await baselineActions.importShape({commit, dispatch, state, rootState} as any,
            importLink("shape"));

        // calls 1-3 are reviewInput ClearDataset/ClearInputComparison commits
        expect(commit.mock.calls[4][0]["type"]).toBe(BaselineMutation.ShapeUpdated);
        expect(commit.mock.calls[4][0]["payload"]["filename"])
            .toBe(importedFilename("shape"));

    }, 10000);

    it("can import population file", async () => {
        const commit = vi.fn();
        const dispatch = vi.fn();

        const state = await getSelectedDatasetState()

        await baselineActions.importPopulation({commit, dispatch, state, rootState} as any,
            importLink("population"));

        expect(commit.mock.calls[1][0]["type"]).toBe(BaselineMutation.PopulationUpdated);
        expect(commit.mock.calls[1][0]["payload"]["filename"])
            .toBe(importedFilename("population"));
    }, 10000);

    it("can import survey", async () => {

        const commit = vi.fn();
        const dispatch = vi.fn();

        const state = await getSelectedDatasetState()

        await surveyAndProgramActions.importSurvey({commit, dispatch, state, rootState} as any,
            importLink("survey"));

        expect(dispatch.mock.calls[0][0]).toBe("setSurveyResponse");
        expect(dispatch.mock.calls[0][1]["filename"])
            .toBe(importedFilename("survey"))
        expect(commit.mock.calls[2][0]["type"]).toBe(SurveyAndProgramMutation.WarningsFetched);
    }, 10000);

    it("can import programme", async () => {

        const commit = vi.fn();
        const dispatch = vi.fn();
        const state = await getSelectedDatasetState()

        await surveyAndProgramActions.importProgram({commit, dispatch, state, rootState} as any,
            importLink("programme"));

        expect(commit.mock.calls[2][0]).toStrictEqual({
            type: "reviewInput/ClearDataset",
            payload: "programme"
        });
        expect(dispatch.mock.calls[0][0]).toBe("setProgramResponse");
        expect(dispatch.mock.calls[0][1]["filename"])
            .toBe(importedFilename("programme"))
        expect(commit.mock.calls[3][0]).toStrictEqual({
            type: "reviewInput/ClearInputComparison"
        });
        expect(commit.mock.calls[4][0]["type"]).toBe(SurveyAndProgramMutation.WarningsFetched);
    }, 10000);

    it("can import anc", async () => {

        const commit = vi.fn();
        const dispatch = vi.fn();

        const state = await getSelectedDatasetState()

        await surveyAndProgramActions.importANC({commit, dispatch, state, rootState} as any,
            importLink("anc"));

        expect(commit.mock.calls[2][0]).toStrictEqual({
            type: "reviewInput/ClearDataset",
            payload: "anc"
        });
        expect(dispatch.mock.calls[0][0]).toBe("setAncResponse");
        expect(dispatch.mock.calls[0][1]["filename"])
            .toBe(importedFilename("anc"));
        expect(commit.mock.calls[3][0]).toStrictEqual({
            type: "reviewInput/ClearInputComparison"
        });
        expect(commit.mock.calls[4][0]["type"]).toBe(SurveyAndProgramMutation.WarningsFetched);
    }, 10000);

    it("hits upload files to adr endpoint and gets appropriate error", async () => {

        const commit = vi.fn();
        const dispatch = vi.fn();
        const root = {
            ...rootState,
            adr: {schemas, datasets: []},
            baseline: {
                selectedDataset: {
                    id: "datasetId",
                    organization: {id: "organisationId"}
                }
            },
            metadata: {
                adrUploadMetadata: {
                    outputSummary: {description: "summary"},
                    outputZip: {description: "zip"}
                }
            },
            adrUpload: {
                uploadComplete: false
            }
        };

        const uploadFilesPayload = {createRelease: false, uploadFiles: [
            {
                resourceType: "type1",
                resourceFilename: "file1",
                resourceId: "id1"
            }
        ] as UploadFile[]}

        await adrUploadActions.uploadFilesToADR({commit, dispatch, rootState: root} as any, uploadFilesPayload);

        expect(commit.mock.calls.length).toBe(3);
        expect(commit.mock.calls[0][0]["type"]).toBe("ADRUploadStarted");
        expect(commit.mock.calls[0][0]["payload"]).toBe(1);
        expect(commit.mock.calls[1][0]["type"]).toBe("ADRUploadProgress");
        expect(commit.mock.calls[1][0]["payload"]).toBe(1);
        expect(commit.mock.calls[2][0]["type"]).toBe("SetADRUploadError");
        expect(commit.mock.calls[2][0]["payload"]["error"]).toBe("OTHER_ERROR");
        expect(dispatch.mock.calls.length).toBe(1);
        expect(dispatch.mock.calls[0][0]).toBe("getUploadFiles");
    }, 10000);

    it("attempts to create release and gets appropriate error", async () => {
        const commit = vi.fn();

        const root = {
            ...rootState,
            baseline: {
                selectedDataset: {
                    id: "datasetId"
                }
            } as any,
            projects: {
                currentProject: {
                    name: "projectName",
                    id: 1,
                    versions: []
                },
                currentVersion: {
                    versionNumber: 1,
                    id: "1",
                    created: "then",
                    updated: "now"
                }
            }
        };

        await adrUploadActions.createRelease({commit, rootState: root} as any);

        expect(commit.mock.calls.length).toBe(1);
        expect(commit.mock.calls[0][0]["type"]).toBe("ReleaseFailed");
        expect(commit.mock.calls[0][0]["payload"]).toStrictEqual({"detail": "Not found: Dataset not found", "error": "ADR_ERROR"});
    });

});

// The dataset the files are imported from, as the baseline state has it once the user has selected it
const getSelectedDatasetState = async () => ({selectedDataset: importDataset});
