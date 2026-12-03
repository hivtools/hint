import type {MutationTree} from "vuex";
import type {PayloadWithType, TranslatableState} from "@/app/types";
import type {Language} from "../translations/locales";
import {localStorageManager} from "@/app/localStorageManager";

export enum LanguageMutation {
    ChangeLanguage = "ChangeLanguage",
    SetUpdatingLanguage = "SetUpdatingLanguage"
}

export const mutations: MutationTree<TranslatableState> = {

    [LanguageMutation.ChangeLanguage](state: TranslatableState, action: PayloadWithType<Language>) {
        state.language = action.payload
        localStorageManager.saveLanguage(state.language)
    },

    [LanguageMutation.SetUpdatingLanguage](state: TranslatableState, action: PayloadWithType<boolean>) {
        state.updatingLanguage = action.payload;
    }
};
