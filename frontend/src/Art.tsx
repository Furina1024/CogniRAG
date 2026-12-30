export function Illustration() {
  return (
    <svg className="illustration" viewBox="0 0 410 150" fill="none" aria-hidden>
      <defs>
        <radialGradient id="a">
          <stop stopColor="#DEDCFF" stopOpacity=".83" />
          <stop offset="1" stopColor="#EFEFFF" stopOpacity="0" />
        </radialGradient>
        <linearGradient id="b" x2=".75" y2="1">
          <stop stopColor="#fff" />
          <stop offset="1" stopColor="#ECECFF" />
        </linearGradient>
        <linearGradient id="c" x2=".8" y2=".9">
          <stop stopColor="#9992FF" />
          <stop offset="1" stopColor="#5346E7" />
        </linearGradient>
        <pattern id="dots" width="10" height="10" patternUnits="userSpaceOnUse">
          <circle cx="5" cy="5" r=".85" fill="#AAA7F6" />
        </pattern>
        <mask id="fade">
          <ellipse cx="205" cy="75" rx="203" ry="72" fill="url(#a)" />
        </mask>
        <filter id="shadow" x="-45%" y="-40%" width="210%" height="210%">
          <feDropShadow
            dx="1"
            dy="6"
            stdDeviation="5"
            floodColor="#5040BB"
            floodOpacity=".15"
          />
        </filter>
        <path
          id="star"
          d="M0 -12 Q1.8 -1.8 11 0 Q1.8 1.8 0 12 Q-1.8 1.8 -11 0 Q-1.8 -1.8 0 -12Z"
        />
      </defs>
      <ellipse cx="205" cy="80" rx="180" ry="70" fill="url(#a)" />
      <path d="M0 0H410V150H0Z" fill="url(#dots)" mask="url(#fade)" />
      <g stroke="#A49DFB" strokeWidth="1.1">
        <ellipse
          cx="205"
          cy="82"
          rx="126"
          ry="33"
          transform="rotate(-12 205 82)"
          strokeDasharray="3 4"
        />
        <path d="M73 53C110 8 336 70 333 105Q331 120 289 120" opacity=".48" />
      </g>
      <g filter="url(#shadow)" strokeLinejoin="round">
        <g transform="rotate(-14 185 80)">
          <rect
            x="155"
            y="36"
            width="70"
            height="88"
            rx="8"
            fill="url(#c)"
            stroke="#6256E6"
          />
          <path
            d="M164 53h40m-40 8h37m-37 9h37m-37 9h37m-37 9h37m-37 9h37"
            stroke="#CAC8FF"
            strokeWidth="2.5"
            strokeLinecap="round"
          />
        </g>
        <g transform="rotate(14 225 85)">
          <rect
            x="195"
            y="37"
            width="66"
            height="85"
            rx="7"
            fill="#DBDCFF"
            stroke="#9993F7"
          />
          <path
            d="M211 53h40m-40 8h40m-40 8h40m-40 8h40m-40 8h40m-40 8h40"
            stroke="#A59FF6"
            strokeWidth="2.5"
            strokeLinecap="round"
          />
        </g>
        <g transform="rotate(3 206 74)">
          <path
            d="M177 23h49l18 18v65q0 8-8 8h-59q-8 0-8-8V31q0-8 8-8Z"
            fill="url(#b)"
            stroke="#8B84EE"
            strokeWidth="1.3"
          />
          <path d="M226 23v12q0 6 6 6h12" fill="#D5D2FF" stroke="#8B84EE" />
          <path
            d="M182 43h26"
            stroke="#6559F0"
            strokeWidth="4"
            strokeLinecap="round"
          />
          <path
            d="M182 55h47m-47 8h38m-38 9h43m-43 9h25m-25 9h20"
            stroke="#B0ADF9"
            strokeWidth="3.4"
            strokeLinecap="round"
          />
        </g>
        <circle
          cx="234"
          cy="95"
          r="22"
          fill="#F7FAFF"
          fillOpacity=".84"
          stroke="#fff"
          strokeWidth="7"
        />
        <circle cx="234" cy="95" r="22" stroke="url(#c)" strokeWidth="5" />
        <path
          d="M251 111l16 16"
          stroke="#5548E3"
          strokeWidth="8"
          strokeLinecap="round"
        />
        <use href="#star" transform="translate(234 95)" fill="#6859EF" />
      </g>
      <use
        href="#star"
        transform="translate(125 56) scale(.8)"
        fill="#766AF9"
      />
      <use
        href="#star"
        transform="translate(278 34) scale(.65)"
        fill="#938BFF"
      />
      <use
        href="#star"
        transform="translate(299 89) scale(.44)"
        fill="#847BFF"
      />
      <circle cx="97" cy="83" r="3.4" fill="#B6B3FC" />
      <circle cx="315" cy="48" r="3" fill="#948BF9" />
      <circle cx="138" cy="119" r="2.7" fill="#978EF8" />
    </svg>
  );
}
