<script lang="ts" setup>
import { Primitive } from 'reka-ui'
import { cva } from 'class-variance-authority'
const variants = cva(
  'btn inline-flex items-center justify-center gap-2 rounded-xl font-bold transition-colors disabled:opacity-50',
  {
    variants: { variant: { default: 'primary', outline: 'outline-button', ghost: 'ghost' } },
    defaultVariants: { variant: 'default' },
  },
)
defineProps<{ variant?: 'default' | 'outline' | 'ghost' }>()
</script>
<template>
  <Primitive as="button" type="button" :class="variants({ variant })"><slot /></Primitive>
</template>
