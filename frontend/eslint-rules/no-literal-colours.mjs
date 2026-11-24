// A CSS fragment reference (url(#mask)) and a selector ([&>#abc]) are not colours.
const colour = /(?:^|[\s[:,_(])(?:#[\da-f]{3,8}\b|(?:rgba?|hsla?|hwb|oklch|oklab|lab|lch|color)\()/i;
const withoutUrls = /url\([^)]*\)/gi;

const rule = {
  meta: { type: "problem", schema: [], messages: { literal: "Use a storefront theme colour." } },
  create(context) {
    function check(node) {
      const value = node.type === "TemplateElement" ? node.value.raw : node.value;
      if (typeof value === "string" && colour.test(value.replace(withoutUrls, ""))) {
        context.report({ node, messageId: "literal" });
      }
    }
    const styles = ':matches(JSXAttribute[name.name="className"], JSXAttribute[name.name="style"], CallExpression[callee.name="cva"], CallExpression[callee.name="cn"])';
    return {
      [styles + " Literal"]: check,
      [styles + " TemplateElement"]: check,
    };
  },
};

export default rule;
