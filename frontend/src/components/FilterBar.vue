<script setup lang="ts">
import { Search } from 'lucide-vue-next'
import { useI18n } from 'vue-i18n'
const query = defineModel<string>()
const { t } = useI18n()
</script>
<template>
  <div class="filter-bar">
    <label class="search"
      ><Search /><input
        v-model="query"
        type="search"
        :placeholder="t('search')"
        :aria-label="t('search')"
    /></label>
    <slot />
  </div>
</template>
