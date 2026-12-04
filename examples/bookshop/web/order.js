import { formatTotal } from "./price.js";
import "./shop.css";

export const checkoutLabel = amount => "Checkout: " + formatTotal(amount);
