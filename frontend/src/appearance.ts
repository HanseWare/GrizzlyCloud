import { defineStore } from 'pinia'
import { ref } from 'vue'
export const useAppearance = defineStore('appearance', () => ({
  dark: ref(localStorage.getItem('theme') !== 'light'),
}))
