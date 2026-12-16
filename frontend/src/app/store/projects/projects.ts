import type {Module} from 'vuex';
import {markRaw} from "vue";
import type {RootState} from "@/app/root";
import {mutations} from "./mutations";
import {actions} from "./actions";
import type {Version, Project, DatasetResource} from "@/app/types";
import type {Error} from "@/app/generated";

export interface ProjectsState {
    currentProject: Project | null,
    currentVersion: Version | null,
    previousProjects: Project[],
    loading: boolean,
    error: Error | null,
    versionUploadInProgress: boolean,
    queuedVersionUploadIntervalId: number;
    versionTime: Date | null,
    cloneProjectError: Error | null,
    cloningProject: boolean
    adrRehydrateOutputZip: DatasetResource | null,
    // If a project load is underway, blocks further mutations from updating local storage
    loadingProject: boolean,
    // The last state this store uploaded, so that an unchanged state is not sent again (see
    // immediateUploadVersionState). It is raw, not reactive: the body can be ~90 KB and nothing renders it.
    lastUploadedState: LastUploadedState
}

export interface LastUploadedState {
    versionId: string | null,
    body: string | null
}

export const initialProjectsState = (): ProjectsState => {
    return {
        currentProject: null,
        currentVersion: null,
        previousProjects: [],
        loading: false,
        error: null,
        versionUploadInProgress: false,
        queuedVersionUploadIntervalId: -1,
        versionTime: null,
        cloneProjectError: null,
        cloningProject: false,
        adrRehydrateOutputZip: null,
        loadingProject: false,
        lastUploadedState: markRaw({versionId: null, body: null})
    }
};

const namespaced = true;

export const projects: Module<ProjectsState, RootState> = {
    namespaced,
    state: initialProjectsState(),
    mutations,
    actions
};
