import type {ActionContext, ActionTree} from "vuex";
import {api} from "@/app/apiService";
import type {HintrVersionState} from "./hintrVersion";
import {HintrVersionMutation} from "./mutations";
import type {RootState} from "@/app/root";

export interface HintrVersionActions {
    getHintrVersion: (store: ActionContext<HintrVersionState, RootState>) => void
}

export const actions: ActionTree<HintrVersionState, RootState> & HintrVersionActions = {

    async getHintrVersion(context) 
    {
        await api<HintrVersionMutation, HintrVersionMutation>(context)
            .withSuccess(HintrVersionMutation.HintrVersionFetched)
            .ignoreErrors()
            .get(`/meta/hintr/version`);
    }
}
