export default {
  output: 'export',
  trailingSlash: true,
  // Leave unset for Vercel or any host serving the site at its root.
  // The embedded demo in public/app/ uses root paths (/app/...), so it only works at the root.
  basePath: process.env.NEXT_PUBLIC_BASE_PATH || '',
};
