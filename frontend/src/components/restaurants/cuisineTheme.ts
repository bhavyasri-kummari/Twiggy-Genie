import {
  CakeSlice,
  ChefHat,
  Coffee,
  Fish,
  Flame,
  Salad,
  Sandwich,
  Soup,
  UtensilsCrossed,
  type LucideIcon,
} from "lucide-react";

export interface CuisineVisual {
  gradient: string;
  accentText: string;
  badgeBg: string;
  icon: LucideIcon;
  tagline: string;
  imageUrl: string;
}

const CUISINE_MAP: Record<string, CuisineVisual> = {
  biryani: {
    gradient: "from-orange-500 via-amber-500 to-red-500",
    accentText: "text-orange-100",
    badgeBg: "bg-white/20 text-white",
    icon: Flame,
    tagline: "Aromatic rice & royal spices",
    imageUrl: "/images/cuisines/biryani.jpg",
  },
  chinese: {
    gradient: "from-rose-600 via-red-500 to-orange-500",
    accentText: "text-rose-100",
    badgeBg: "bg-white/20 text-white",
    icon: Soup,
    tagline: "Bold wok flavors & noodles",
    imageUrl: "/images/cuisines/chinese.jpg",
  },
  desserts: {
    gradient: "from-pink-500 via-rose-400 to-amber-400",
    accentText: "text-pink-50",
    badgeBg: "bg-white/20 text-white",
    icon: CakeSlice,
    tagline: "Sweet finishes & classic treats",
    imageUrl: "/images/cuisines/desserts.jpg",
  },
  healthy: {
    gradient: "from-emerald-500 via-teal-500 to-cyan-500",
    accentText: "text-emerald-50",
    badgeBg: "bg-white/20 text-white",
    icon: Salad,
    tagline: "Fresh, light & nourishing bowls",
    imageUrl: "/images/cuisines/healthy.jpg",
  },
  "north indian": {
    gradient: "from-amber-600 via-orange-500 to-rose-500",
    accentText: "text-amber-50",
    badgeBg: "bg-white/20 text-white",
    icon: ChefHat,
    tagline: "Rich gravies & tandoori favorites",
    imageUrl: "/images/cuisines/north-indian.jpg",
  },
  seafood: {
    gradient: "from-sky-500 via-cyan-500 to-teal-500",
    accentText: "text-sky-50",
    badgeBg: "bg-white/20 text-white",
    icon: Fish,
    tagline: "Coastal spice & fresh catch",
    imageUrl: "/images/cuisines/seafood.jpg",
  },
  "south indian": {
    gradient: "from-lime-600 via-emerald-500 to-amber-500",
    accentText: "text-lime-50",
    badgeBg: "bg-white/20 text-white",
    icon: Coffee,
    tagline: "Crisp dosas & temple classics",
    imageUrl: "/images/cuisines/south-indian.jpg",
  },
  "street food": {
    gradient: "from-amber-500 via-orange-500 to-pink-500",
    accentText: "text-amber-50",
    badgeBg: "bg-white/20 text-white",
    icon: Sandwich,
    tagline: "Tangy chaats & lively bites",
    imageUrl: "/images/cuisines/street-food.jpg",
  },
};

const DEFAULT_VISUAL: CuisineVisual = {
  gradient: "from-brand-500 via-orange-500 to-amber-500",
  accentText: "text-orange-50",
  badgeBg: "bg-white/20 text-white",
  icon: UtensilsCrossed,
  tagline: "Curated local dining",
  imageUrl: "/images/cuisines/north-indian.jpg",
};

export function getCuisineVisual(cuisine: string | null | undefined): CuisineVisual {
  if (!cuisine) return DEFAULT_VISUAL;
  return CUISINE_MAP[cuisine.trim().toLowerCase()] ?? DEFAULT_VISUAL;
}

const DISH_IMAGE_EXACT: Record<string, string> = {
  "aloo paratha": "/images/dishes/naan-breads.jpg",
  "bhel puri": "/images/dishes/bhel-puri.jpg",
  "butter chicken": "/images/dishes/butter-chicken.jpg",
  "chettinad chicken": "/images/dishes/butter-chicken.jpg",
  "chicken kathi roll": "/images/dishes/vada-pav.jpg",
  "chilli paneer": "/images/dishes/chilli-paneer.jpg",
  "chocolate brownie": "/images/dishes/chocolate-brownie.jpg",
  "chole bhature": "/images/dishes/naan-breads.jpg",
  "crab masala": "/images/dishes/prawn-curry.jpg",
  dabeli: "/images/dishes/vada-pav.jpg",
  "dal makhani": "/images/dishes/dal-makhani.jpg",
  "egg biryani": "/images/dishes/chicken-biryani.jpg",
  "egg fried rice": "/images/dishes/saffron-rice.jpg",
  "fish fry": "/images/dishes/fish-fry.jpg",
  "fruit custard": "/images/dishes/rasmalai.jpg",
  "grilled chicken bowl": "/images/dishes/buddha-bowl.jpg",
  "gulab jamun": "/images/dishes/gulab-jamun.jpg",
  "hyderabadi chicken biryani": "/images/dishes/chicken-biryani.jpg",
  "idli sambar": "/images/dishes/idli-vada.jpg",
  "jeera rice": "/images/dishes/saffron-rice.jpg",
  "kadai paneer": "/images/dishes/paneer-butter-masala.jpg",
  "kung pao chicken": "/images/dishes/chilli-paneer.jpg",
  "lemon rice": "/images/dishes/saffron-rice.jpg",
  "masala dosa": "/images/dishes/masala-dosa.jpg",
  "medu vada": "/images/dishes/idli-vada.jpg",
  "millet khichdi": "/images/dishes/quinoa-bowl.jpg",
  "mutton biryani": "/images/dishes/dum-biryani.jpg",
  "mysore masala dosa": "/images/dishes/masala-dosa.jpg",
  "paneer biryani": "/images/dishes/saffron-rice.jpg",
  "paneer butter masala": "/images/dishes/paneer-butter-masala.jpg",
  "paneer tikka salad": "/images/dishes/paneer-salad.jpg",
  "pani puri": "/images/dishes/pani-puri.jpg",
  "pav bhaji": "/images/dishes/pav-bhaji.jpg",
  "peanut chikki": "/images/dishes/gulab-jamun.jpg",
  "prawn curry": "/images/dishes/prawn-curry.jpg",
  "quinoa salad": "/images/dishes/quinoa-bowl.jpg",
  rasmalai: "/images/dishes/rasmalai.jpg",
  "rava upma": "/images/dishes/idli-vada.jpg",
  "rogan josh": "/images/dishes/butter-chicken.jpg",
  "schezwan fried rice": "/images/dishes/saffron-rice.jpg",
  "sprouts chaat": "/images/dishes/bhel-puri.jpg",
  "vada pav": "/images/dishes/vada-pav.jpg",
  "veg dum biryani": "/images/dishes/saffron-rice.jpg",
  "veg hakka noodles": "/images/dishes/hakka-noodles.jpg",
  "veg manchurian": "/images/dishes/veg-manchurian.jpg",
  "veg thali": "/images/dishes/dal-makhani.jpg",
  "veg thali (coastal)": "/images/cuisines/south-indian.jpg",
};

const DISH_KEYWORD_RULES: ReadonlyArray<readonly [string, string]> = [
  ["brownie", "/images/dishes/chocolate-brownie.jpg"],
  ["rasmalai", "/images/dishes/rasmalai.jpg"],
  ["gulab", "/images/dishes/gulab-jamun.jpg"],
  ["dosa", "/images/dishes/masala-dosa.jpg"],
  ["idli", "/images/dishes/idli-vada.jpg"],
  ["vada pav", "/images/dishes/vada-pav.jpg"],
  ["vada", "/images/dishes/idli-vada.jpg"],
  ["pani puri", "/images/dishes/pani-puri.jpg"],
  ["bhel", "/images/dishes/bhel-puri.jpg"],
  ["pav bhaji", "/images/dishes/pav-bhaji.jpg"],
  ["noodles", "/images/dishes/hakka-noodles.jpg"],
  ["manchurian", "/images/dishes/veg-manchurian.jpg"],
  ["prawn", "/images/dishes/prawn-curry.jpg"],
  ["crab", "/images/dishes/prawn-curry.jpg"],
  ["fish", "/images/dishes/fish-fry.jpg"],
  ["salad", "/images/dishes/paneer-salad.jpg"],
  ["quinoa", "/images/dishes/quinoa-bowl.jpg"],
  ["paneer butter", "/images/dishes/paneer-butter-masala.jpg"],
  ["paneer", "/images/dishes/paneer-butter-masala.jpg"],
  ["dal", "/images/dishes/dal-makhani.jpg"],
  ["paratha", "/images/dishes/naan-breads.jpg"],
  ["bhature", "/images/dishes/naan-breads.jpg"],
  ["chicken biryani", "/images/dishes/chicken-biryani.jpg"],
  ["mutton biryani", "/images/dishes/dum-biryani.jpg"],
  ["biryani", "/images/dishes/saffron-rice.jpg"],
  ["rice", "/images/dishes/saffron-rice.jpg"],
  ["butter chicken", "/images/dishes/butter-chicken.jpg"],
  ["chicken", "/images/dishes/butter-chicken.jpg"],
];

export function getDishImageUrl(
  dishName: string | null | undefined,
  cuisine?: string | null,
): string {
  if (dishName) {
    const normalized = dishName.trim().toLowerCase();
    if (DISH_IMAGE_EXACT[normalized]) {
      return DISH_IMAGE_EXACT[normalized];
    }
    const stripped = normalized.replace(/\s*\([^)]*\)\s*$/, "").trim();
    if (DISH_IMAGE_EXACT[stripped]) {
      return DISH_IMAGE_EXACT[stripped];
    }
    for (const [keyword, url] of DISH_KEYWORD_RULES) {
      if (stripped.includes(keyword)) {
        return url;
      }
    }
  }
  return getCuisineVisual(cuisine).imageUrl;
}

export const POPULAR_CUISINES: readonly string[] = [
  "Biryani",
  "North Indian",
  "South Indian",
  "Chinese",
  "Street Food",
  "Healthy",
  "Seafood",
  "Desserts",
];
