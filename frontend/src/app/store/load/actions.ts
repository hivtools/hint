import type {ActionContext, ActionTree} from "vuex";
import {LoadingState, type LoadState, type RehydrateProjectResponse} from "./state";
import {emptyState, type RootState} from "@/app/root";
import {api} from "@/app/apiService";
import {
    constructRehydrateProjectState,
    flatMapControlSections,
} from "@/app/utils";
import type {DatasetResource, Dict, LocalSessionFile, VersionDetails} from "@/app/types";
import {sessionStorageManager} from "@/app/sessionStorageManager";
import {router} from "@/app/router";
import {initialStepperState} from "../stepper/stepper";
import type {DynamicFormData} from "@reside-ic/vue-next-dynamic-form";
import type {ModelCalibrateState} from "../modelCalibrate/modelCalibrate";
import type {LoadMutations} from "./mutations";
import {ProjectsMutations} from "../projects/mutations";
import {reloadPage} from "@/app/leavePage";

export type LoadErrorActionTypes = "LoadFailed" | "RehydrateResultError"
export type LoadActionTypes = keyof Omit<LoadMutations, LoadErrorActionTypes>

export interface LoadActions {
    preparingRehydrate: (store: ActionContext<LoadState, RootState>, file: FormData) => void
    preparingRehydrateFromAdr: (store: ActionContext<LoadState, RootState>, file: DatasetResource) => void
    loadFromVersion: (store: ActionContext<LoadState, RootState>, versionDetails: VersionDetails) => void
    updateStoreState: (store: ActionContext<LoadState, RootState>, savedState: Partial<RootState>) => void
    clearLoadState: (store: ActionContext<LoadState, RootState>) => void
}

export const actions: ActionTree<LoadState, RootState> & LoadActions = {

    async loadFromVersion(context, versionDetails) {
        const {commit} = context;
        commit({type: "SettingFiles", payload: null});

        const completeLoad = () => {
            getFilesAndLoad(context, versionDetails.files, JSON.parse(versionDetails.state));
        };

        const home = "/";
        completeLoad();
        if (router.currentRoute.value.path !== home) {
            router.push(home);
        }
    },

    async updateStoreState(context, savedState) {
        //File hashes have now been set for the version in backend, so we save the state from the file we're loading into
        //session storage then reload the page, to follow exactly the same fetch and reload procedure as page refresh
        //NB load state is not included in the saved state, so we will default back to NotLoading on page reload.

        const compatibleState = migrateState(savedState);

        const {commit} = context;
        // Note that we can end up with a race condition here, if we save the partial state and then an action
        // completed in between the new project state being saved and the reload completing it can break the
        // state. So we commit a mutation to SetLoadingProject which will block any further mutations being committed
        commit({type: `projects/${ProjectsMutations.SetLoadingProject}`, payload: true}, {root:true});
        sessionStorageManager.savePartialState(compatibleState);
        reloadPage();
    },

    async clearLoadState({commit}) {
        commit({type: "LoadStateCleared", payload: null});
    },

    async preparingRehydrate(context, formData) {
        const {commit} = context
        commit({type: "StartPreparingRehydrate", payload: null});
        await api<LoadActionTypes, LoadErrorActionTypes>(context)
            .withSuccess("RehydrateResult")
            .withError("RehydrateResultError")
            .postAndReturn<RehydrateProjectResponse>("/rehydrate/zip", formData)
            .then(async (response) => {
                if (response && response.data) {
                    await rehydrateFromState(context, response.data);
                }
            })
    },

    async preparingRehydrateFromAdr(context, datasetResource) {
        const {commit} = context
        commit({type: "StartPreparingRehydrate", payload: null});
        await api<LoadActionTypes, LoadErrorActionTypes>(context)
            .withSuccess("RehydrateResult")
            .withError("RehydrateResultError")
            .postAndReturn<RehydrateProjectResponse>("/rehydrate/adr", datasetResource)
            .then(async (response) => {
                if (response && response.data) {
                    await rehydrateFromState(context, response.data);
                }
            })
    },
};

const rehydrateFromState = async (context: ActionContext<LoadState, RootState>, data: RehydrateProjectResponse) => {
    const {rootGetters, state, dispatch, rootState} = context

    const {files, savedState} = constructRehydrateProjectState(data)

    if (!rootGetters.isGuest) {
        await dispatch("projects/createProject",
            {
                name: state.newProjectName,
                isUploaded: true
            }, {root: true});
            
        savedState.projects!.currentProject = rootState.projects.currentProject
        savedState.projects!.currentVersion = rootState.projects.currentVersion

        const newRootState = {...emptyState(rootState.currentUser), ...savedState}

        Object.assign(rootState, newRootState);
    }
    await getFilesAndLoad(context, files, savedState)
}

async function getFilesAndLoad(context: ActionContext<LoadState, RootState>,
                               files: any,
                               savedState: Partial<RootState>) {
    savedState.stepper!.steps = initialStepperState().steps
    const {dispatch, state} = context;
    await api<LoadActionTypes, LoadErrorActionTypes>(context)
        .withSuccess("UpdatingState")
        .withError("LoadFailed")
        .postAndReturn<Dict<LocalSessionFile>>("/session/files", files)
        .then((response) => {
            if (response && response.data) {
                if (state.loadingState != LoadingState.LoadFailed) {
                    dispatch("updateStoreState", savedState);
                }
            }
        });
}

export enum Ordering {
    LESS, GREATER, EQUAL
}

export const getVersionOrdering = (version1: string, version2: string) => {
    const numericVersion1 = version1.split(".").map(parseInt);
    const numericVersion2 = version2.split(".").map(parseInt);

    for (let i = 0; i < 3; i++) {
        if (numericVersion1[i] < numericVersion2[i]) {
            return Ordering.LESS;
        }
        if (numericVersion1[i] > numericVersion2[i]) {
            return Ordering.GREATER;
        }
    }
    return Ordering.EQUAL;
};

const migrateState = (savedState: Partial<RootState>) => {
    if (!savedState.version || getVersionOrdering(savedState.version, "2.0.0") === Ordering.LESS) {
        // Backwards compatibility fix: projects which calibrated before bug fix in mrc-3126 have empty calibrate options
        const {modelCalibrate} = savedState;
        if (modelCalibrate?.result && Object.keys(modelCalibrate.options).length === 0) {
            savedState = {
                ...savedState,
                modelCalibrate: {...modelCalibrate, options: getCalibrateOptions(modelCalibrate)}
            }
        }
    }

    if (!savedState.version || getVersionOrdering(savedState.version, "2.39.1") === Ordering.LESS) {        
        // Backward compatibility fix: projects which calibrated before mrc-4538 have metadata embedded in result
        const {modelCalibrate} = savedState;
        if (modelCalibrate?.result) {
            savedState = {
                ...savedState,
                modelCalibrate: {
                    ...modelCalibrate,
                    warnings: modelCalibrate.result.warnings
                }
            }
        }
    }

    if (!savedState.version || getVersionOrdering(savedState.version, "3.8.0") === Ordering.LESS) {
        // Backwards compatibility fix: we changed the plot names in the plot refactoring epic mrc-4856 so we remove
        // modelOutput state where plot names were hardcoded in the selected tab field
        savedState.modelOutput = {
            selectedTab: "choropleth",
            loading: {
                bar: false,
                bubble: false,
                comparison: false,
                map: false,
                table: false
            }
        }
    }

    return savedState;
}

// getCalibrateOptions extracts calibrate options from Dynamic Form, this allows
// backward compatibility supports for calibrate option bug
const getCalibrateOptions = (modelCalibrate: ModelCalibrateState): DynamicFormData => {
    const allControlGroups = flatMapControlSections(modelCalibrate.optionsFormMeta.controlSections);
    return allControlGroups.reduce<DynamicFormData>((options, option): DynamicFormData => {
        option.controls.forEach(option => {
            options[option.name] = option.value || null
        })
        return options
    }, {})
}
