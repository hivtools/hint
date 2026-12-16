import type {ActionContext, ActionTree, Commit, Dispatch} from 'vuex';
import type {BaselineState} from "./baseline";
import {api} from "@/app/apiService";
import type {PjnzResponse, PopulationResponse, ShapeResponse, ValidateBaselineResponse} from "@/app/generated";
import {BaselineMutation, datasetResourceChanged} from "./mutations";
import {buildData, findResource, getFilenameFromImportUrl, getFilenameFromUploadFormData} from "@/app/utils";
import type {DatasetResourceSet, DatasetResource, ADRSchemas, UploadImportPayload} from "@/app/types";
import type {RootState} from "@/app/root";
import { ReviewInputMutation } from '../reviewInput/mutations';
import { DATASET_TYPE } from '../surveyAndProgram/actions';
import {sessionStorageManager} from "@/app/sessionStorageManager";

export interface BaselineActions {
    refreshDatasetMetadata: (store: ActionContext<BaselineState, RootState>) => void
    importPJNZ: (store: ActionContext<BaselineState, RootState>, url: string) => void
    importShape: (store: ActionContext<BaselineState, RootState>, url: string) => void,
    importPopulation: (store: ActionContext<BaselineState, RootState>, url: string) => void,
    uploadPJNZ: (store: ActionContext<BaselineState, RootState>, formData: FormData) => void
    uploadShape: (store: ActionContext<BaselineState, RootState>, formData: FormData) => void,
    uploadPopulation: (store: ActionContext<BaselineState, RootState>, formData: FormData) => void,
    deletePJNZ: (store: ActionContext<BaselineState, RootState>) => void
    deleteShape: (store: ActionContext<BaselineState, RootState>) => void,
    deleteAll: (store: ActionContext<BaselineState, RootState>) => void,
    deletePopulation: (store: ActionContext<BaselineState, RootState>) => void,
    getBaselineData: (store: ActionContext<BaselineState, RootState>) => void
    validate: (store: ActionContext<BaselineState, RootState>) => void
}

const uploadCallback = async (dispatch: Dispatch, response: any) => {
    if (response) {
        await dispatch('validate');
    }
    await dispatch("surveyAndProgram/validateSurveyAndProgramData", {}, {root: true});
}

function commitClearReviewInputDataset(commit: Commit, dataType: string) {
    if (dataType == DATASET_TYPE.SHAPE || dataType == DATASET_TYPE.PJNZ) {
        // These review input plots both use shape and PJNZ to create the plot
        commit({type: `reviewInput/${ReviewInputMutation.ClearDataset}`, payload: DATASET_TYPE.ART}, {root: true});
        commit({type: `reviewInput/${ReviewInputMutation.ClearDataset}`, payload: DATASET_TYPE.ANC}, {root: true});
        commit({type: `reviewInput/${ReviewInputMutation.ClearInputComparison}`}, {root: true});
    }
}

interface UploadImportOptions {
    url: string
    payload: FormData | UploadImportPayload
}

async function uploadOrImportPJNZ(context: ActionContext<BaselineState, RootState>, options: UploadImportOptions, filename: string) {
    const {commit, dispatch} = context;
    commit({type: BaselineMutation.PJNZUpdated, payload: null});
    commitClearReviewInputDataset(commit, DATASET_TYPE.PJNZ);
    await api<BaselineMutation, BaselineMutation>(context)
        .withSuccess(BaselineMutation.PJNZUpdated)
        .withError(BaselineMutation.PJNZUploadError)
        .freezeResponse()
        .postAndReturn<PjnzResponse>(options.url, options.payload)
        .then((response) => {
            uploadCallback(dispatch, response);
            if (!response) {
                commit({type: BaselineMutation.PJNZErroredFile, payload: filename});
            }
        });
}

async function uploadOrImportPopulation(context: ActionContext<BaselineState, RootState>, options: UploadImportOptions, filename: string) {
    const {commit, dispatch} = context;
    commit({type: BaselineMutation.PopulationUpdated, payload: null});
    await api<BaselineMutation, BaselineMutation>(context)
        .withSuccess(BaselineMutation.PopulationUpdated)
        .withError(BaselineMutation.PopulationUploadError)
        .freezeResponse()
        .postAndReturn<PopulationResponse>(options.url, options.payload)
        .then((response) => {
            uploadCallback(dispatch, response);
            if (!response) {
                commit({type: BaselineMutation.PopulationErroredFile, payload: filename});
            }
        });
}

async function uploadOrImportShape(context: ActionContext<BaselineState, RootState>, options: UploadImportOptions, filename: string) {
    const {commit, dispatch} = context;
    commit({type: BaselineMutation.ShapeUpdated, payload: null});
    commitClearReviewInputDataset(commit, DATASET_TYPE.SHAPE);
    await api<BaselineMutation, BaselineMutation>(context)
        .withSuccess(BaselineMutation.ShapeUpdated)
        .withError(BaselineMutation.ShapeUploadError)
        .freezeResponse()
        .postAndReturn<ShapeResponse>(options.url, options.payload)
        .then((response) => {
            uploadCallback(dispatch, response);
            if (!response) {
                commit({type: BaselineMutation.ShapeErroredFile, payload: filename});
            }
        });
}

export const actions: ActionTree<BaselineState, RootState> & BaselineActions = {

    async refreshDatasetMetadata(context) {
        const { commit, state, rootState, rootGetters } = context
        if (state.selectedDataset) {
            let url = `/adr/datasets/${state.selectedDataset.id}`;
            if (state.selectedDataset.release) {
                url += '?' + new URLSearchParams({release: state.selectedDataset.release});
            }
            const schemas = rootState.adr.schemas!
            await api(context)
                .ignoreErrors()
                .ignoreSuccess()
                .get(url)
                .then((response) => {
                    if (response) {
                        const metadata = response.data;
                        const availableResources = rootGetters ? rootGetters["baseline/selectedDatasetAvailableResources"] : {}
                        const exceptions = { // where DatasetResource keys do not match ADRSchemas keys
                            pop: "population",
                            program: "programme"
                        }
                        const resources: { [k in keyof DatasetResourceSet]?: DatasetResource | null } = {}

                        Object.entries(availableResources).forEach(([key]) => {
                            // If an available resource has a value, find the resource (using the alternate schema key where needed)
                            // and add it to the committed object under the original key
                            const schemaKey = key in exceptions ? exceptions[key as "pop" || "program"] : key
                            resources[key as keyof typeof resources] = key ? findResource(metadata, schemas[schemaKey as keyof ADRSchemas]) : null
                        })

                        // This runs on a timer. Only commit a real change: every commit makes the app upload
                        // the whole project state to the server
                        const current = state.selectedDataset?.resources
                        const changed = !!current && (Object.keys(current) as (keyof DatasetResourceSet)[])
                            .some(key => datasetResourceChanged(current[key], resources[key]))
                        if (changed) {
                            commit(BaselineMutation.UpdateDatasetResources,
                                { ...resources } as DatasetResourceSet)
                        }
                    }
                });
        }
    },

    async importPJNZ(context, url) {
        if (url) {
            const data = buildData (context.state.selectedDataset, url, "pjnz")
            await uploadOrImportPJNZ(context, {url: "/adr/pjnz", payload: data},
                getFilenameFromImportUrl(url));
        }
    },

    async importPopulation(context, url) {
        if (url) {
            const data = buildData (context.state.selectedDataset, url, "pop")
            await uploadOrImportPopulation(context, {url: "/adr/population", payload: data},
                getFilenameFromImportUrl(url));
        }
    },

    async importShape(context, url) {
        if (url) {
            const data = buildData (context.state.selectedDataset, url, "shape")
            await uploadOrImportShape(context, {url: "/adr/shape", payload: data},
                getFilenameFromImportUrl(url));
        }
    },

    async uploadPJNZ(context, formData) {
        await uploadOrImportPJNZ(context, {url: "/baseline/pjnz", payload: formData},
            getFilenameFromUploadFormData(formData));
    },

    async uploadShape(context, formData) {
        await uploadOrImportShape(context, {url: "/baseline/shape", payload: formData},
            getFilenameFromUploadFormData(formData));
    },

    async uploadPopulation(context, formData) {
        await uploadOrImportPopulation(context, {url: "/baseline/population", payload: formData},
            getFilenameFromUploadFormData(formData));
    },

    async deletePJNZ(context) {
        const {commit, dispatch} = context;
        commitClearReviewInputDataset(commit, DATASET_TYPE.PJNZ);
        await api<BaselineMutation, BaselineMutation>(context)
            .delete("/baseline/pjnz")
            .then((response) => {
                if (response) {
                    commit({type: BaselineMutation.PJNZUpdated, payload: null});
                    uploadCallback(dispatch, response)
                }
            });
    },

    async deleteShape(context) {
        const {commit, dispatch} = context;
        commitClearReviewInputDataset(commit, DATASET_TYPE.SHAPE);
        await api<BaselineMutation, BaselineMutation>(context)
            .delete("/baseline/shape")
            .then((response) => {
                if (response) {
                    commit({type: BaselineMutation.ShapeUpdated, payload: null});
                    uploadCallback(dispatch, response)
                }
            });
    },

    async deletePopulation(context) {
        const {commit, dispatch} = context;
        await api<BaselineMutation, BaselineMutation>(context)
            .delete("/baseline/population")
            .then((response) => {
                if (response) {
                    commit({type: BaselineMutation.PopulationUpdated, payload: null});
                    uploadCallback(dispatch, response)
                }
            });
    },

    async deleteAll(store) {
        await Promise.all([
            actions.deletePJNZ(store),
            actions.deleteShape(store),
            actions.deletePopulation(store)
        ]);
    },

    async getBaselineData(context) {
        const {commit, dispatch} = context;
        if (!sessionStorageManager.getVersionId()) {
            // A tab with no version open has no files to get. A new tab is one: it starts on the projects page.
            // The server refuses a request with no version (403 INVALID_VERSION). Then the front end sends the tab back
            // to the start.
            commit({type: "Ready", payload: true});
            return;
        }
        await Promise.all([
            api<BaselineMutation, BaselineMutation>(context)
                .ignoreErrors()
                .withSuccess(BaselineMutation.PJNZUpdated)
                .freezeResponse()
                .get<PjnzResponse>("/baseline/pjnz"),
            api<BaselineMutation, BaselineMutation>(context)
                .ignoreErrors()
                .withSuccess(BaselineMutation.PopulationUpdated)
                .freezeResponse()
                .get<PjnzResponse>("/baseline/population"),
            api<BaselineMutation, BaselineMutation>(context)
                .ignoreErrors()
                .withSuccess(BaselineMutation.ShapeUpdated)
                .freezeResponse()
                .get<PjnzResponse>("/baseline/shape")
        ]);

        await dispatch('validate');

        commit({type: "Ready", payload: true});
    },

    async validate(context) {
        const {commit} = context;
        commit({type: "Validating", payload: null});
        await api<BaselineMutation, BaselineMutation>(context)
            .withSuccess(BaselineMutation.Validated)
            .withError(BaselineMutation.BaselineError)
            .freezeResponse()
            .get<ValidateBaselineResponse>("/baseline/validate");
    }
};
