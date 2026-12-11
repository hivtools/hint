import {
    mockADRState,
    mockAxios,
    mockBaselineState,
    mockDataset,
    mockDatasetResource,
    mockError,
    mockFailure,
    mockMetadataState,
    mockPopulationResponse,
    mockRootState,
    mockShapeResponse,
    mockSuccess,
    mockValidateBaselineResponse
} from "../mocks";
import {actions} from "@/app/store/baseline/actions";
import {BaselineMutation} from "@/app/store/baseline/mutations";
import {expectClearReviewInputCommits, expectEqualsFrozen, testUploadErrorCommitted} from "../testHelpers";
import type {ADRSchemas} from "@/app/types";
import type {Mock} from "vitest";
import {sessionStorageManager} from "@/app/sessionStorageManager";

const adrSchemas: ADRSchemas = {
    baseUrl: "adr.com",
    pjnz: "pjnz",
    population: "pop",
    shape: "shape",
    survey: "survey",
    programme: "program",
    anc: "anc",
    outputZip: "zip",
    outputSummary: "summary",
    outputComparison: "comparison"
};

const rootState = mockRootState({
    adr: mockADRState({schemas: adrSchemas}),
    metadata: mockMetadataState()
});


const mockFormData = {
    get: (key: string) => {
        return key == "file" ? {name: "file.txt"} : null;
    }
};

const datasetResources = [
    {
        id: "1",
        url: "something.com",
        last_modified: "2020-11-01",
        metadata_modified: "2020-11-02",
        resource_type: "pop",
        name: "Pop resource"
    },
    {
        id: "2",
        url: "something.com",
        last_modified: "2020-11-03",
        metadata_modified: "2020-11-04",
        resource_type: "pjnz",
        name: "PJNZ resource"
    },
    {
        id: "3",
        url: "something.com",
        last_modified: "2020-11-05",
        metadata_modified: "2020-11-06",
        resource_type: "shape",
        name: "Shape resource"
    },
    {
        id: "4",
        url: "something.com",
        last_modified: "2020-11-07",
        metadata_modified: "2020-11-08",
        resource_type: "survey",
        name: "Survey resource"
    },
    {
        id: "5",
        url: "something.com",
        last_modified: "2020-11-09",
        metadata_modified: "2020-11-10",
        resource_type: "program",
        name: "Program resource"
    },
    {
        id: "6",
        url: "something.com",
        last_modified: "2020-11-11",
        metadata_modified: "2020-11-12",
        resource_type: "anc",
        name: "ANC resource"
    },
    {
        id: "8",
        url: "something.com",
        last_modified: "2020-10-01",
        metadata_modified: "2020-10-02",
        resource_type: "random",
        name: "Random resource"
    },
]

const availableResources = {
    pjnz: mockDatasetResource({
        id: "2",
        url: "something.com",
        lastModified: "2020-11-03",
        metadataModified: "2020-11-04",
        name: "PJNZ resource"
    }),
    shape: mockDatasetResource({
        id: "3",
        url: "something.com",
        lastModified: "2020-11-05",
        metadataModified: "2020-11-06",
        name: "Shape resource"
    }),
    pop: mockDatasetResource({
        id: "1",
        url: "something.com",
        lastModified: "2020-11-01",
        metadataModified: "2020-11-02",
        name: "Pop resource"
    }),
    survey: mockDatasetResource({
        id: "4",
        url: "something.com",
        lastModified: "2020-11-07",
        metadataModified: "2020-11-08",
        name: "Survey resource"
    }),
    program: mockDatasetResource({
        id: "5",
        url: "something.com",
        lastModified: "2020-11-09",
        metadataModified: "2020-11-10",
        name: "Program resource"
    }),
    anc: mockDatasetResource({
        id: "6",
        url: "something.com",
        lastModified: "2020-11-11",
        metadataModified: "2020-11-12",
        name: "ANC resource"
    })
}

describe("Baseline actions", () => {

    beforeEach(() => {
        // stop apiService logging to console
        console.log = vi.fn();
        mockAxios.reset();
        // A tab with an open version. The requests for data use the id of this version.
        sessionStorageManager.saveVersionId("version-1");
    });

    afterEach(() => {
        (console.log as Mock).mockClear();
        sessionStorageManager.saveVersionId(null);
    });

    it("asks for no baseline data and marks the state ready when the tab has no version open", async () => {
        sessionStorageManager.saveVersionId(null);
        const commit = vi.fn();
        const dispatch = vi.fn();
        await actions.getBaselineData({commit, dispatch, rootState, state: {iso3: ""}} as any);

        expect(mockAxios.history["get"].length).toBe(0);
        expect(dispatch).not.toHaveBeenCalled();
        expect(commit).toBeCalledTimes(1);
        expect(commit.mock.calls[0][0]).toStrictEqual({type: BaselineMutation.Ready, payload: true});
    });

    it("sets country and iso3 after PJNZ file upload and validates", async () => {

        mockAxios.onPost(`/baseline/pjnz`)
            .reply(200, mockSuccess({data: {country: "Malawi", iso3: "MWI"}}));

        const commit = vi.fn();
        const state = mockBaselineState({iso3: "MWI"});
        const dispatch = vi.fn();

        await actions.uploadPJNZ({commit, state, dispatch, rootState} as any, mockFormData as any);

        checkPJNZImportUpload(commit, dispatch)
    });

    it("sets country and iso3 after PJNZ import and validates", async () => {
        const url = "/adr/pjnz"
        mockAxios.onPost(url)
            .reply(200, mockSuccess({data: {country: "Malawi", iso3: "MWI"}}));

        const commit = vi.fn();
        const state = mockBaselineState({iso3: "MWI", selectedDataset: {id: "1", resources: {pjnz: {id: "123"}}}} as any);
        const dispatch = vi.fn();
        await actions.importPJNZ({commit, state, dispatch, rootState} as any, "some-url");

        expectValidAdrImportPayload(url)

        checkPJNZImportUpload(commit, dispatch)
    });

    const checkPJNZImportUpload = (commit: Mock, dispatch: Mock) => {
        expect(commit.mock.calls.length).toBe(5);
        expect(commit.mock.calls[0][0]).toStrictEqual({type: BaselineMutation.PJNZUpdated, payload: null});
        expectClearReviewInputCommits(commit, 1);
        expectEqualsFrozen(commit.mock.calls[4][0], {
            type: BaselineMutation.PJNZUpdated,
            payload: {data: {country: "Malawi", iso3: "MWI"}}
        });

        expect(dispatch.mock.calls.length).toBe(2);

        expect(dispatch.mock.calls[0][0]).toBe("validate");
        expect(dispatch.mock.calls[1][0]).toBe("surveyAndProgram/validateSurveyAndProgramData");
    }

    it("upload PJNZ does not validate if error occurs", async () => {
        mockAxios.onPost(`/baseline/pjnz`)
            .reply(400, mockFailure("test error"));

        const commit = vi.fn();
        const state = mockBaselineState();
        const dispatch = vi.fn();
        await actions.uploadPJNZ({commit, state, dispatch, rootState} as any, mockFormData as any);

        expect(dispatch.mock.calls.length).toBe(1);
        expect(dispatch.mock.calls[0][0]).toBe("surveyAndProgram/validateSurveyAndProgramData")
    });

    it("import PJNZ does not validate if error occurs", async () => {
        mockAxios.onPost(`/adr/pjnz`)
            .reply(400, mockFailure("test error"));

        const commit = vi.fn();
        const state = mockBaselineState();
        const dispatch = vi.fn();
        await actions.importPJNZ({commit, state, dispatch, rootState} as any, "some-url/some-file.txt");

        expect(dispatch.mock.calls.length).toBe(1);
        expect(dispatch.mock.calls[0][0]).toBe("surveyAndProgram/validateSurveyAndProgramData")

        expect(commit.mock.calls.length).toBe(6);
        expect(commit.mock.calls[0][0]).toStrictEqual({type: "PJNZUpdated", payload: null});
        expectClearReviewInputCommits(commit, 1);
        expect(commit.mock.calls[4][0]).toStrictEqual({type: "PJNZUploadError", payload: mockError("test error")});
        expect(commit.mock.calls[5][0]).toStrictEqual({type: "PJNZErroredFile", payload: "some-file.txt"});
    });

    testUploadErrorCommitted("/baseline/pjnz",
        BaselineMutation.PJNZUploadError,
        BaselineMutation.PJNZUpdated,
        BaselineMutation.PJNZErroredFile,
        "file.txt",
        mockFormData,
        actions.uploadPJNZ,
        true);

    it("commits response and validates after shape file upload", async () => {

        const mockShape = mockShapeResponse();
        mockAxios.onPost(`/baseline/shape`)
            .reply(200, mockSuccess(mockShape));

        const commit = vi.fn();
        const dispatch = vi.fn();
        await actions.uploadShape({commit, dispatch, rootState} as any, mockFormData as any);

        checkShapeImportUpload(commit, dispatch, mockShape);
    });

    it("import Shape commits error if error occurs", async () => {
        mockAxios.onPost(`/adr/shape`)
            .reply(400, mockFailure("test error"));

        const commit = vi.fn();
        const state = mockBaselineState();
        const dispatch = vi.fn();
        await actions.importShape({commit, state, dispatch, rootState} as any, "some-url/some-file.txt");

        expect(dispatch.mock.calls.length).toBe(1);
        expect(dispatch.mock.calls[0][0]).toBe("surveyAndProgram/validateSurveyAndProgramData");

        expect(commit.mock.calls.length).toBe(6);
        expect(commit.mock.calls[0][0]).toStrictEqual({type: "ShapeUpdated", payload: null});
        expectClearReviewInputCommits(commit, 1);
        expect(commit.mock.calls[4][0]).toStrictEqual({type: "ShapeUploadError", payload: mockError("test error")});
        expect(commit.mock.calls[5][0]).toStrictEqual({type: "ShapeErroredFile", payload: "some-file.txt"});
    });

    it("commits response and validates after shape file import", async () => {
        const url = "/adr/shape"
        const mockShape = mockShapeResponse();
        mockAxios.onPost(url)
            .reply(200, mockSuccess(mockShape));

        const state = mockBaselineState({selectedDataset: {id: "1", resources: {shape: {id: "123"}}}} as any)

        const commit = vi.fn();
        const dispatch = vi.fn();
        await actions.importShape({commit, dispatch, state, rootState} as any, "some-url");

        expectValidAdrImportPayload(url)

        checkShapeImportUpload(commit, dispatch, mockShape);
    });

    testUploadErrorCommitted(
        "/baseline/shape",
        "ShapeUploadError",
        "ShapeUpdated",
        "ShapeErroredFile",
        "file.txt",
        mockFormData,
        actions.uploadShape,
        true);

    const checkShapeImportUpload = (commit: Mock, dispatch: Mock, mockShape: any) => {
        expect(commit.mock.calls.length).toBe(5);
        expect(commit.mock.calls[0][0]).toStrictEqual({
            type: BaselineMutation.ShapeUpdated,
            payload: null
        });

        expectClearReviewInputCommits(commit, 1);

        expectEqualsFrozen(commit.mock.calls[4][0], {
            type: BaselineMutation.ShapeUpdated,
            payload: mockShape
        });

        expect(dispatch.mock.calls.length).toBe(2);
        expect(dispatch.mock.calls[0][0]).toBe("validate");

        expect(dispatch.mock.calls[1][0]).toBe("surveyAndProgram/validateSurveyAndProgramData");
        expect(dispatch.mock.calls[1][2]).toStrictEqual({root: true});
    };


    it("commits response and validates after population file upload", async () => {

        const mockPop = mockPopulationResponse();
        mockAxios.onPost(`/baseline/population`)
            .reply(200, mockSuccess(mockPop));

        const commit = vi.fn();
        const dispatch = vi.fn();
        await actions.uploadPopulation({commit, dispatch, rootState} as any, mockFormData as any);

        checkPopulationImportUpload(commit, dispatch, mockPop);
    });

    it("commits response and validates after population file import", async () => {
        const url = "/adr/population"

        const mockPop = mockPopulationResponse();
        mockAxios.onPost(url)
            .reply(200, mockSuccess(mockPop));

        const state = mockBaselineState({selectedDataset: {id: "1", resources: {pop: {id: "123"}}}} as any)

        const commit = vi.fn();
        const dispatch = vi.fn();
        await actions.importPopulation({commit, dispatch, state, rootState} as any, "some-url");

        expectValidAdrImportPayload(url)

        checkPopulationImportUpload(commit, dispatch, mockPop);
    });

    const checkPopulationImportUpload = (commit: Mock, dispatch: Mock, mockPop: any) => {
        expect(commit.mock.calls.length).toBe(2);
        expect(commit.mock.calls[0][0]).toStrictEqual({
            type: BaselineMutation.PopulationUpdated,
            payload: null
        });

        expectEqualsFrozen(commit.mock.calls[1][0], {
            type: BaselineMutation.PopulationUpdated,
            payload: mockPop
        });

        expect(dispatch.mock.calls.length).toBe(2);
        expect(dispatch.mock.calls[0][0]).toBe("validate");

        expect(dispatch.mock.calls[1][0]).toBe("surveyAndProgram/validateSurveyAndProgramData");
        expect(dispatch.mock.calls[1][2]).toStrictEqual({root: true});
    };


    it("import Population commits error if error occurs", async () => {
        mockAxios.onPost(`/adr/population`)
            .reply(400, mockFailure("test error"));

        const commit = vi.fn();
        const state = mockBaselineState();
        const dispatch = vi.fn();
        await actions.importPopulation({commit, state, dispatch, rootState} as any, "some-url/some-file.txt");

        expect(dispatch.mock.calls.length).toBe(1);
        expect(dispatch.mock.calls[0][0]).toBe("surveyAndProgram/validateSurveyAndProgramData");

        expect(commit.mock.calls.length).toBe(3);
        expect(commit.mock.calls[0][0]).toStrictEqual({type: "PopulationUpdated", payload: null});
        expect(commit.mock.calls[1][0]).toStrictEqual({
            type: "PopulationUploadError",
            payload: mockError("test error")
        });
        expect(commit.mock.calls[2][0]).toStrictEqual({type: "PopulationErroredFile", payload: "some-file.txt"});
    });


    testUploadErrorCommitted(
        "/baseline/population",
        "PopulationUploadError",
        "PopulationUpdated",
        "PopulationErroredFile",
        "file.txt",
        mockFormData,
        actions.uploadPopulation);

    it("gets baseline data, commits and marks state as ready", async () => {

        const mockShape = mockShapeResponse();
        const mockPopulation = mockPopulationResponse();
        mockAxios.onGet(`/baseline/pjnz`)
            .reply(200, mockSuccess({data: {country: "Malawi", iso3: "Malawi"}, filename: "test.pjnz"}));

        mockAxios.onGet(`/baseline/shape`)
            .reply(200, mockSuccess(mockShape));

        mockAxios.onGet(`/baseline/population`)
            .reply(200, mockSuccess(mockPopulation));

        const state = {iso3: "Malawi"}

        const commit = vi.fn();
        const dispatch = vi.fn();
        await actions.getBaselineData({commit, dispatch, rootState, state} as any);

        const calls = commit.mock.calls.map((callArgs) => callArgs[0]["type"]);
        expect(calls).toContain(BaselineMutation.PJNZUpdated);
        expect(calls).toContain(BaselineMutation.ShapeUpdated);
        expect(calls).toContain(BaselineMutation.PopulationUpdated);
        expect(calls).toContain(BaselineMutation.Ready);

        const payloads = commit.mock.calls.map((callArgs) => callArgs[0]["payload"]);
        expect(payloads.filter(p => Object.isFrozen(p)).length).toBe(4);
        //ready payload is true, which is frozen by definition

        expect(dispatch).toHaveBeenCalledTimes(1)
        expect(dispatch.mock.calls[0][0]).toBe("validate")
    });

    it("commits response on validate", async () => {
        const mockValidateResponse = mockValidateBaselineResponse();
        mockAxios.onGet(`/baseline/validate`)
            .reply(200, mockSuccess(mockValidateResponse));

        const commit = vi.fn();
        await actions.validate({commit, rootState} as any);

        //commits to Validating first
        expect(commit.mock.calls[0][0]).toStrictEqual({
            type: BaselineMutation.Validating,
            payload: null
        });

        //then commits response from api
        expect(commit.mock.calls[1][0]).toStrictEqual({
            type: BaselineMutation.Validated,
            payload: mockValidateResponse
        });
    });

    it("commits response on validate error", async () => {
        mockAxios.onGet(`/baseline/validate`)
            .reply(400, mockFailure("Baseline is inconsistent"));

        const commit = vi.fn();
        await actions.validate({commit, rootState} as any);

        //commits to Validating first
        expect(commit.mock.calls[0][0]).toStrictEqual({
            type: BaselineMutation.Validating,
            payload: null
        });

        //then commits response from api
        expect(commit.mock.calls[1][0]).toStrictEqual({
            type: BaselineMutation.BaselineError,
            payload: mockError("Baseline is inconsistent")
        });
    });

    it("fails silently and marks state ready if getting baseline data fails", async () => {

        mockAxios.onGet(`/baseline/pjnz`)
            .reply(500);

        mockAxios.onGet(`/baseline/shape`)
            .reply(500);

        mockAxios.onGet(`/baseline/population`)
            .reply(500);

        const commit = vi.fn();
        const dispatch = vi.fn();
        const state = {iso3: ""}
        await actions.getBaselineData({commit, dispatch, rootState, state} as any);

        expect(commit).toBeCalledTimes(1);
        expect(commit.mock.calls[0][0]["type"]).toBe(BaselineMutation.Ready);
    });

    it("deletes pjnz and dispatches validation actions", async () => {

        mockAxios.onDelete("/baseline/pjnz")
            .reply(200, mockSuccess(true));

        const commit = vi.fn();
        const dispatch = vi.fn();
        await actions.deletePJNZ({commit, dispatch, rootState} as any);
        expect(commit.mock.calls.length).toBe(4);
        expectClearReviewInputCommits(commit, 0);
        expect(commit.mock.calls[3][0]["type"]).toBe(BaselineMutation.PJNZUpdated);
        expectValidationActionsDispatched(dispatch)
    });

    it("deletes shape and dispatches validation actions", async () => {

        mockAxios.onDelete("/baseline/shape")
            .reply(200, mockSuccess(true));

        const commit = vi.fn();
        const dispatch = vi.fn();
        await actions.deleteShape({commit, dispatch, rootState} as any);
        expect(commit.mock.calls.length).toBe(4);
        expectClearReviewInputCommits(commit, 0);
        expect(commit.mock.calls[3][0]["type"]).toBe(BaselineMutation.ShapeUpdated);
        expectValidationActionsDispatched(dispatch)
    });

    it("deletes population and dispatches validation actions", async () => {

        mockAxios.onDelete("/baseline/population")
            .reply(200, mockSuccess(true));

        const commit = vi.fn();
        const dispatch = vi.fn();
        await actions.deletePopulation({commit, dispatch, rootState} as any);
        expect(commit.mock.calls[0][0]["type"]).toBe(BaselineMutation.PopulationUpdated);
        expectValidationActionsDispatched(dispatch)
    });

    it("deletes all", async () => {
        mockAxios.onDelete("/baseline/pjnz")
            .reply(200, mockSuccess(true));
        mockAxios.onDelete("/baseline/shape")
            .reply(200, mockSuccess(true));
        mockAxios.onDelete("/baseline/population")
            .reply(200, mockSuccess(true));

        const commit = vi.fn();
        const dispatch = vi.fn();
        await actions.deleteAll({commit, dispatch, rootState} as any);
        expect(mockAxios.history["delete"].length).toBe(3)
    });

    it("refreshes dataset metadata", async () => {

        mockAxios.onGet("/adr/datasets/1234")
            .reply(200, mockSuccess({
                resources: datasetResources
            }))

        const commit = vi.fn();
        const state = mockBaselineState({
            selectedDataset: mockDataset({ id: "1234" })
        });

        const rootGetters = {
            "baseline/selectedDatasetAvailableResources": availableResources
        }

        await actions.refreshDatasetMetadata({ commit, rootState, state, rootGetters } as any);

        expect(commit.mock.calls[0][0]).toBe(BaselineMutation.UpdateDatasetResources);
        expect(commit.mock.calls[0][1]).toEqual(availableResources);
    });

    it("refreshDatasetMetadata commits nothing when the resources are unchanged", async () => {
        mockAxios.onGet("/adr/datasets/1234")
            .reply(200, mockSuccess({
                resources: datasetResources
            }))

        const commit = vi.fn();
        const state = mockBaselineState({
            selectedDataset: mockDataset({id: "1234", resources: structuredClone(availableResources) as any})
        });

        const rootGetters = {
            "baseline/selectedDatasetAvailableResources": availableResources
        }

        await actions.refreshDatasetMetadata({ commit, rootState, state, rootGetters } as any);

        expect(mockAxios.history.get.length).toBe(1);
        expect(commit).not.toHaveBeenCalled();
    });

    it("refreshDatasetMetadata commits when a resource has been modified", async () => {
        mockAxios.onGet("/adr/datasets/1234")
            .reply(200, mockSuccess({
                resources: datasetResources
            }))

        const commit = vi.fn();
        const resources = structuredClone(availableResources) as any;
        resources.pjnz.lastModified = "2020-01-01";
        const state = mockBaselineState({
            selectedDataset: mockDataset({id: "1234", resources})
        });

        const rootGetters = {
            "baseline/selectedDatasetAvailableResources": availableResources
        }

        await actions.refreshDatasetMetadata({ commit, rootState, state, rootGetters } as any);

        expect(commit).toHaveBeenCalledTimes(1);
        expect(commit.mock.calls[0][0]).toBe(BaselineMutation.UpdateDatasetResources);
        expect(commit.mock.calls[0][1]).toEqual(availableResources);
    });

    it("refreshDatasetMetadata can handle missing resources", async () => {

        mockAxios.onGet("/adr/datasets/1234")
            .reply(200, mockSuccess({
                resources: [
                    {
                        url: "something.com",
                        last_modified: "2020-11-01",
                        metadata_modified: "2020-11-02",
                        resource_type: "random"
                    },

                ]
            }))

        const commit = vi.fn();
        // The dataset held a PJNZ resource, which has since been removed
        const state = mockBaselineState({
            selectedDataset: mockDataset({id: "1234", resources: {...mockDataset().resources, pjnz: mockDatasetResource()}})
        });

        const rootGetters = {
            "baseline/selectedDatasetAvailableResources": availableResources
        }

        await actions.refreshDatasetMetadata({ commit, rootState, state, rootGetters } as any);

        expect(commit.mock.calls[0][0]).toBe(BaselineMutation.UpdateDatasetResources);
        expect(commit.mock.calls[0][1]).toEqual({
            pjnz: null,
            shape: null,
            pop: null,
            survey: null,
            program: null,
            anc: null
        });
    });

    it("refreshDatasetMetadata attempts to retrieve all available resources", async () => {

        mockAxios.onGet("/adr/datasets/1234")
            .reply(200, mockSuccess({
                resources: datasetResources
            }))

        const resources = {
            shape: null,
            pjnz: availableResources.pjnz,
            pop: null,
            survey: null,
            program: null,
            anc: null
        }

        const expectResources = {
            shape: availableResources.shape,
            pjnz: availableResources.pjnz,
            pop: availableResources.pop,
            survey: availableResources.survey,
            program: availableResources.program,
            anc: availableResources.anc
        }

        const commit = vi.fn();
        const state = mockBaselineState({
            selectedDataset: mockDataset({ id: "1234" })
        });

        const rootGetters = {
            "baseline/selectedDatasetAvailableResources": resources
        }

        await actions.refreshDatasetMetadata({ commit, rootState, state, rootGetters } as any);

        expect(commit.mock.calls[0][0]).toBe(BaselineMutation.UpdateDatasetResources);
        expect(commit.mock.calls[0][1]).toEqual(expectResources);
    });

    it("refreshDatasetMetadata takes release into account", async () => {
        const state = mockBaselineState({
            selectedDataset: mockDataset({id: "1234", release: "2.0"})
        });

        await actions.refreshDatasetMetadata({rootState, state} as any);

        expect(mockAxios.history["get"][0]["url"]).toBe("/adr/datasets/1234?release=2.0");
    });

    it("refreshDatasetMetadata does nothing if no dataset", async () => {
        const commit = vi.fn();
        const state = mockBaselineState();
        await actions.refreshDatasetMetadata({commit, rootState, state} as any);
        expect(commit.mock.calls.length).toBe(0);
    });

    it("refreshDatasetMetadata does nothing if api call fails", async () => {
        mockAxios.onGet("/adr/datasets/1234")
            .reply(500);

        const commit = vi.fn();
        const state = mockBaselineState({
            selectedDataset: mockDataset({id: "1234"})
        });
        await actions.refreshDatasetMetadata({commit, rootState, state} as any);
        expect(commit.mock.calls.length).toBe(0);
    });

    it("does not call import PJNZ if url is missing", async () => {
        const commit = vi.fn();
        await actions.importPJNZ({commit, rootState} as any, "");

        expect(commit.mock.calls.length).toBe(0);
    });

    it("does not call import shape if url is missing", async () => {
        const commit = vi.fn();
        await actions.importShape({commit, rootState} as any, "");

        expect(commit.mock.calls.length).toBe(0);
    });

    it("does not call import population if url is missing", async () => {
        const commit = vi.fn();
        await actions.importPopulation({commit, rootState} as any, "");

        expect(commit.mock.calls.length).toBe(0);
    });

});

const expectValidationActionsDispatched = (dispatch: Mock) => {
    expect(dispatch.mock.calls[0][0]).toBe("validate");
    expect(dispatch.mock.calls[1][0]).toBe("surveyAndProgram/validateSurveyAndProgramData");
    expect(dispatch.mock.calls[1][2]).toStrictEqual({root: true});
}

export const expectValidAdrImportPayload = (url: string) => {
    expect(mockAxios.history.post.length).toBe(1)
    expect(mockAxios.history.post[0].url).toBe(url)
    expect(JSON.parse(mockAxios.history.post[0].data)).toEqual({
        url: "some-url",
        datasetId: "1",
        resourceId: "123"
    })
}
