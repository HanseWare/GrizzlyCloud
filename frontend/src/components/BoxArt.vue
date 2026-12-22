<template>
  <svg class="box-art" viewBox="0 0 640 310" fill="none" aria-hidden="true">
    <defs>
      <linearGradient id="wave">
        <stop stop-color="#5EEFFF" stop-opacity="0" />
        <stop offset=".35" stop-color="#0AF2FF" />
        <stop offset=".7" stop-color="#538FFF" />
        <stop offset="1" stop-color="#FF37C1" />
      </linearGradient>
      <linearGradient id="front" x1="0" x2="1" y2="1">
        <stop stop-color="#239BC5" />
        <stop offset=".14" stop-color="#166EA8" />
        <stop offset=".58" stop-color="#194784" />
        <stop offset=".95" stop-color="#0F2255" />
        <stop offset="1" stop-color="#462A85" />
      </linearGradient>
      <linearGradient id="side">
        <stop stop-color="#1D3E83" />
        <stop offset=".12" stop-color="#10225C" />
        <stop offset=".56" stop-color="#0C1639" />
        <stop offset=".91" stop-color="#3D246B" />
        <stop offset="1" stop-color="#E132AE" />
      </linearGradient>
      <linearGradient id="lid" x1="0" x2="1" y2=".2">
        <stop stop-color="#5EECFC" />
        <stop offset=".22" stop-color="#2DB8DF" />
        <stop offset=".83" stop-color="#3055BD" />
        <stop offset="1" stop-color="#D157DF" />
      </linearGradient>
      <linearGradient id="ear" x1="0" x2="1" y2=".35">
        <stop stop-color="#BCFEFF" />
        <stop offset=".25" stop-color="#30D1EA" />
        <stop offset=".62" stop-color="#2372BD" />
        <stop offset=".9" stop-color="#2B4794" />
        <stop offset="1" stop-color="#C564EB" />
      </linearGradient>
      <linearGradient id="edge" x1="0" x2="1" y2=".15">
        <stop stop-color="#73FAFF" />
        <stop offset=".25" stop-color="#269AD8" />
        <stop offset=".78" stop-color="#2F57AF" />
        <stop offset="1" stop-color="#F95AD8" />
      </linearGradient>
      <radialGradient id="halo">
        <stop stop-color="#05112B" stop-opacity=".9" />
        <stop offset=".6" stop-color="#012757" stop-opacity=".8" />
        <stop offset="1" stop-color="#276DD9" stop-opacity="0" />
      </radialGradient>
      <pattern
        id="speaker"
        width="4.25"
        height="4.25"
        patternUnits="userSpaceOnUse"
        patternTransform="rotate(10)"
      >
        <circle cx="2" cy="2.5" r="1.45" fill="#6993DE" opacity=".55" />
        <circle cx="2" cy="2" r="1.4" fill="#041029" />
      </pattern>
      <filter id="blur" x="-60%" y="-100%" width="220%" height="300%">
        <feGaussianBlur stdDeviation="5" />
      </filter>
    </defs>
    <g stroke="url(#wave)">
      <path
        v-for="i in 28"
        :key="i"
        :d="`M-50 ${220 + i * 2} C 128 ${282 - i * 3.7} 132 ${85 + i * 5} 268 ${128 + i * 0.35} S 474 ${333 - i * 2.7} 694 ${10 + i * 5}`"
        :opacity="0.15 + i * 0.015"
        stroke-width=".85"
      />
      <path
        d="M-50 248C128 230 132 155 268 133S474 295 694 80"
        stroke-width="9"
        filter="url(#blur)"
        opacity=".8"
      />
      <path d="M-50 248C128 230 132 155 268 133S474 295 694 80" stroke-width="2.5" />
      <ellipse cx="385" cy="258" rx="240" ry="28" fill="url(#halo)" stroke-opacity=".3" />
      <ellipse cx="385" cy="258" rx="187" ry="21" stroke-opacity=".8" />
      <ellipse
        cx="385"
        cy="258"
        rx="186"
        ry="22"
        stroke-width="5"
        filter="url(#blur)"
        opacity=".5"
      />
    </g>
    <g fill="#ACEFFF">
      <circle
        v-for="i in 46"
        :key="i"
        :cx="86 + ((i * 287) % 546)"
        :cy="20 + ((i * 135) % 251)"
        :r="(i % 3) * 0.55 + 0.3"
        :opacity="0.2 + (i % 6) * 0.1"
      />
    </g>
    <g transform="translate(255 12)">
      <ellipse cx="130" cy="240" rx="102" ry="15" fill="#020719" filter="url(#blur)" />
      <path
        d="M19 97Q17 77 36 70L92 48Q103 44 120 46L219 58Q240 60 240 81V191Q240 212 229 217L171 246Q162 250 144 247L41 228Q19 224 19 204Z"
        fill="url(#side)"
        stroke="url(#edge)"
        stroke-width="3"
      />
      <path
        d="M19 96Q18 76 41 78L141 91Q163 94 163 112V228Q162 249 144 247L41 228Q19 224 19 204Z"
        fill="url(#front)"
      />
      <path
        d="M29 77Q35 76 47 77L143 89Q156 91 166 87L227 62Q216 57 202 57L115 46Q101 44 89 49Z"
        fill="url(#lid)"
      />
      <path
        d="M20 88Q21 72 43 75L139 88Q158 90 166 87L228 63"
        stroke="url(#edge)"
        stroke-width="2"
      />
      <path d="M39 79L139 92Q162 93 161 115V230" stroke="#38A8E8" opacity=".35" stroke-width="2" />
      <path d="M20 92V203Q21 225 39 227" stroke="#56E8FF" stroke-width="2" opacity=".9" />
      <path
        d="M239 77V193Q239 212 229 216L174 244"
        stroke="#F854DE"
        stroke-width="2"
        opacity=".9"
      />
      <path
        d="M31 103Q30 89 46 91L135 103Q149 105 149 120V217Q149 232 135 230L44 214Q31 211 31 197Z"
        fill="url(#speaker)"
        opacity=".93"
      />
      <path
        d="M177 111Q177 101 186 96L222 81Q231 77 231 88V192Q231 201 223 205L186 222Q177 226 177 215Z"
        fill="url(#speaker)"
        opacity=".52"
      />
      <path
        d="M83 64L118 53Q124 51 130 52L183 58Q193 59 187 62L155 74Q149 76 143 75L85 68Q78 67 83 64"
        fill="#0C4386"
        stroke="#44CFEF"
        stroke-opacity=".65"
      />
      <path d="M89 64L124 53 187 60 150 73Z" fill="#1E63A5" />
      <path
        d="M43 69C43 63 58 47 59 35C61 20 85 23 84 39L78 69C77 77 43 77 43 69Z"
        fill="url(#ear)"
        stroke="#77EAFF"
        stroke-width="1.6"
      />
      <path
        d="M175 76L178 31C179 14 203 13 206 30L218 64Q220 72 202 78Q178 83 175 76Z"
        fill="url(#ear)"
        stroke="url(#edge)"
        stroke-width="1.6"
      />
      <ellipse cx="121" cy="79" rx="8" ry="3" fill="#48FDF7" filter="url(#blur)" />
      <ellipse cx="121" cy="79" rx="5.5" ry="1.6" fill="#8CFFF7" />
    </g>
  </svg>
</template>
