import {RootMutation} from "../root/mutations";
import {ErrorsMutation} from "../errors/mutations";
import {DownloadResultsMutation} from "../downloadResults/mutations";
import type {ActionContext, ActionTree} from "vuex";
import type {ProjectsState} from "./projects";
import type {RootState} from "@/app/root";
import {api} from "@/app/apiService";
import {ProjectsMutations} from "./mutations";
import {serialiseState, sessionStorageManager} from "@/app/sessionStorageManager";
import type {CurrentProject, Project, Version, VersionDetails, VersionIds} from "@/app/types";
import {ModelCalibrateMutation} from "../modelCalibrate/mutations";
import {ModelRunMutation} from "../modelRun/mutations";

export interface versionPayload {
    version: VersionIds,
    name?: string,
    note?: string
}

export interface projectPayload {
    projectId: number,
    name?: string,
    note?: string
}

export interface CreateProjectPayload {
    name: string,
    isUploaded?: boolean
}

export interface ProjectsActions {
    createProject: (store: ActionContext<ProjectsState, RootState>, payload: CreateProjectPayload) => void,
    getProjects: (store: ActionContext<ProjectsState, RootState>) => void
    getCurrentProject: (store: ActionContext<ProjectsState, RootState>) => void
    ensureGuestVersion: (store: ActionContext<ProjectsState, RootState>) => void
    queueVersionStateUpload: (store: ActionContext<ProjectsState, RootState>, interval?: number | null) => void,
    newVersion: (store: ActionContext<ProjectsState, RootState>, note: string) => void,
    loadVersion: (store: ActionContext<ProjectsState, RootState>, version: VersionIds) => void
    deleteProject: (store: ActionContext<ProjectsState, RootState>, projectId: number) => void
    deleteVersion: (store: ActionContext<ProjectsState, RootState>, versionIds: VersionIds) => void
    promoteVersion: (store: ActionContext<ProjectsState, RootState>, versionPayload: versionPayload) => void,
    userExists: (store: ActionContext<ProjectsState, RootState>, email: string) => Promise<boolean>
    cloneProject: (store: ActionContext<ProjectsState, RootState>, payload: CloneProjectPayload) => void
    renameProject: (store: ActionContext<ProjectsState, RootState>, projectPayload: projectPayload) => void
    updateVersionNote: (store: ActionContext<ProjectsState, RootState>, versionPayload: versionPayload) => void
    updateProjectNote: (store: ActionContext<ProjectsState, RootState>, payload: projectPayload) => void
}

export interface CloneProjectPayload {
    projectId: number
    emails: string[]
}

export const actions: ActionTree<ProjectsState, RootState> & ProjectsActions = {

    // unlike most actions, rather than committing a mutation this returns a boolean
    // value which can be used directly by the caller
    async userExists(context, email) {
        const result = await api(context)
            .ignoreSuccess()
            .ignoreErrors()
            .get<boolean>(`/user/${email}/exists`);

        if (result) {
            return result.data
        } else {
            // an error occurred, probably because the email address wasn't in a valid format
            return false
        }
    },

    async cloneProject(context, payload) {
        const {commit} = context;
        commit({type: ProjectsMutations.CloningProject, payload: true});

        await api<ProjectsMutations, ProjectsMutations>(context)
            .withSuccess(ProjectsMutations.CloningProject)
            .withError(ProjectsMutations.CloneProjectError)
            .postAndReturn(`/project/${payload.projectId}/clone`, {emails: payload.emails});
    },

    async createProject(context, payload) {
        const {commit, state, dispatch} = context;

        //Ensure we have saved the current version
        if (state.currentVersion) {
            immediateUploadVersionState(context);
        }

        //Stop polling for results when action in progress
        commit({type: `downloadResults/${DownloadResultsMutation.ResetIds}`}, {root: true});
        commit({type: `modelCalibrate/${ModelCalibrateMutation.ResetIds}`}, {root: true});
        commit({type: `modelRun/${ModelRunMutation.ResetIds}`}, {root: true});

        commit({type: ProjectsMutations.SetLoading, payload: true});
        await api<RootMutation, ProjectsMutations>(context)
            .withSuccess(RootMutation.SetProject, true)
            .withError(ProjectsMutations.ProjectError)
            .postAndReturn<string>("/project", payload)
            .then(() => {
                dispatch("getProjects")
            })
    },

    async getProjects(context, isLoading = true) {
        const {commit} = context;

        if (isLoading) {
            commit({type: ProjectsMutations.SetLoading, payload: true});
        }

        await api<ProjectsMutations, ProjectsMutations>(context)
            .withSuccess(ProjectsMutations.SetPreviousProjects)
            .withError(ProjectsMutations.ProjectError)
            .get<Project[]>("/projects/");
    },

    async getCurrentProject(context) {
        const {rootGetters, commit} = context;
        if (!rootGetters.isGuest) {
            commit({type: ProjectsMutations.SetLoading, payload: true});
            if (sessionStorageManager.getVersionId()) {
                await api<ProjectsMutations, ProjectsMutations>(context)
                    .withSuccess(ProjectsMutations.SetCurrentProject)
                    .withError(ProjectsMutations.ProjectError)
                    .get<CurrentProject>("/project/current");
            } else {
                // A tab with no version open, e.g. a new tab, starts on the projects page
                commit({type: ProjectsMutations.SetCurrentProject, payload: {project: null, version: null}});
            }
            commit({type: ProjectsMutations.SetLoading, payload: false});
        }
    },

    // A guest has no project to open. The server gives each guest tab its own version to work on.
    async ensureGuestVersion(context) {
        const {rootGetters} = context;
        if (rootGetters.isGuest && !sessionStorageManager.getVersionId()) {
            const response = await api<ProjectsMutations, ErrorsMutation>(context)
                .ignoreSuccess()
                .withError(`errors/${ErrorsMutation.ErrorAdded}` as ErrorsMutation, true)
                .postAndReturn<Version>("/guest/version");
            if (response && response.data) {
                sessionStorageManager.saveVersionId(response.data.id);
            }
        }
    },

    async queueVersionStateUpload(context, interval = null) {
        const {state, commit} = context;
        if (state.currentVersion) {
            // remove any existing queued upload, as this request should supersede it
            commit({type: ProjectsMutations.ClearQueuedVersionUpload});

            const queuedId: number = window.setInterval(() => {
                // wait for any ongoing uploads to finish before starting a new one
                if (!state.versionUploadInProgress) {
                    commit({type: ProjectsMutations.ClearQueuedVersionUpload});
                    immediateUploadVersionState(context);
                }
            }, interval || 2000);

            // record the newly queued upload
            commit({type: ProjectsMutations.SetQueuedVersionUpload, payload: queuedId});
        }
    },

    async updateVersionNote(context, versionPayload: versionPayload) {
        const {dispatch} = context
        const {projectId, versionId} = versionPayload.version
        const note = versionPayload.note

        await api<ProjectsMutations, ErrorsMutation>(context)
            .ignoreSuccess()
            .withError(`errors/${ErrorsMutation.ErrorAdded}` as ErrorsMutation, true)
            .postAndReturn(`/project/${projectId}/version/${versionId}/note`, {note})
            .then(() => {
                dispatch("getProjects", false);
            });
    },

    async newVersion(context, note) {
        const {state} = context;
        await immediateUploadVersionState(context);

        const projectId = state.currentProject && state.currentProject.id;
        const versionId = state.currentVersion && state.currentVersion.id;
        await api<ProjectsMutations, ErrorsMutation>(context)
            .withSuccess(ProjectsMutations.VersionCreated)
            .withError(`errors/${ErrorsMutation.ErrorAdded}` as ErrorsMutation, true)
            .postAndReturn(`project/${projectId}/version`, {parent: versionId, note})
    },

    async updateProjectNote(context, payload) {
        const {dispatch} = context
        const projectId = payload.projectId
        const note = payload.note
        await api<ProjectsMutations, ErrorsMutation>(context)
            .ignoreSuccess()
            .withError(`errors/${ErrorsMutation.ErrorAdded}` as ErrorsMutation, true)
            .postAndReturn(`project/${projectId}/note`, {note})
            .then(() => {
                dispatch("getProjects", false);
            });
    },

    async loadVersion(context, version) {
        const {commit, dispatch, state} = context;
        commit({type: `downloadResults/${DownloadResultsMutation.ResetIds}`}, {root: true});
        commit({type: ProjectsMutations.SetLoading, payload: true});
        await api<ProjectsMutations, ProjectsMutations>(context)
            .ignoreSuccess()
            .withError(ProjectsMutations.ProjectError)
            .get<VersionDetails>(`project/${version.projectId}/version/${version.versionId}`)
            .then((response: any) => {
                if (state.error === null) {
                    // The files are attached to the version this tab sends in X-Version-Id, so it must be this one
                    sessionStorageManager.saveVersionId(version.versionId);
                    dispatch("load/loadFromVersion", response.data, {root: true})
                }
            });
    },

    async deleteProject(context, projectId) {
        const {commit, dispatch, state} = context;

        if (state.currentProject && state.currentProject.id === projectId) {
            commit({type: ProjectsMutations.ClearCurrentVersion});
        }
        await api<ProjectsMutations, ProjectsMutations>(context)
            .ignoreSuccess()
            .withError(ProjectsMutations.ProjectError)
            .delete(`project/${projectId}`)
            .then(() => {
                dispatch("getProjects");
            });
    },

    async deleteVersion(context, versionIds) {
        const versionId = versionIds.versionId;
        const projectId = versionIds.projectId;
        const {commit, dispatch, state} = context;

        if (state.currentVersion && state.currentVersion.id === versionId) {
            commit({type: ProjectsMutations.ClearCurrentVersion});
        }
        await api<ProjectsMutations, ProjectsMutations>(context)
            .ignoreSuccess()
            .withError(ProjectsMutations.ProjectError)
            .delete(`project/${projectId}/version/${versionId}`)
            .then(() => {
                dispatch("getProjects");
            });
    },

    async promoteVersion(context, versionPayload: versionPayload) {
        const {dispatch} = context;
        const {projectId, versionId} = versionPayload.version
        const name = versionPayload.name
        const note = versionPayload.note

        await api<ProjectsMutations, ErrorsMutation>(context)
            .ignoreSuccess()
            .withError(`errors/${ErrorsMutation.ErrorAdded}` as ErrorsMutation, true)
            .postAndReturn(`/project/${projectId}/version/${versionId}/promote`, {name, note})
            .then(() => {
                dispatch("getProjects");
            });
    },

    async renameProject(context, projectPayload: projectPayload) {
        const {state, dispatch} = context;
        const {projectId, name, note} = projectPayload

        await api<ProjectsMutations, ErrorsMutation>(context)
            .ignoreSuccess()
            .withError(`errors/${ErrorsMutation.ErrorAdded}` as ErrorsMutation, true)
            .postAndReturn(`/project/${projectId}/rename`, {name, note})
            .then(() => {
                if (state.currentProject && state.currentProject.id === projectId) {
                    dispatch("getCurrentProject")
                }
                dispatch("getProjects");
            });
    }
};

// The last state this tab uploaded for a version, so that an unchanged state is not sent again.
// It is kept outside the store: it can be ~90 KB and nothing needs to react to it.
let lastUploadedState: {versionId: string, body: string} | null = null;

// Only for tests, which upload the same state to the same version many times
export function forgetLastUploadedState() {
    lastUploadedState = null;
}

async function immediateUploadVersionState(context: ActionContext<ProjectsState, RootState>) {
    const {commit, rootState} = context;
    const projectId = rootState.projects.currentProject && rootState.projects.currentProject.id;
    const versionId = rootState.projects.currentVersion && rootState.projects.currentVersion.id;
    if (projectId && versionId) {
        const body = JSON.stringify(serialiseState(rootState));
        if (lastUploadedState && lastUploadedState.versionId === versionId && lastUploadedState.body === body) {
            // The server already has exactly this state for this version
            return;
        }
        commit({type: ProjectsMutations.SetVersionUploadInProgress, payload: true});
        const response = await api<ProjectsMutations, ErrorsMutation>(context)
            .withSuccess(ProjectsMutations.VersionUploadSuccess)
            .withError(`errors/${ErrorsMutation.ErrorAdded}` as ErrorsMutation, true)
            .postAndReturn(`/project/${projectId}/version/${versionId}/state`, body,
                {"Content-Type": "application/json"});
        if (response) {
            // Remember it only once the server has it, so a failed upload is tried again next time
            lastUploadedState = {versionId, body};
        }
        commit({type: ProjectsMutations.SetVersionUploadInProgress, payload: false});
    }
}
