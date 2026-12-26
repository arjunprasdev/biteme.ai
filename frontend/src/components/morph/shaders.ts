// Ashima Arts 3D simplex noise (MIT) + BiteMe living-morph displacement and pearl/iridescent shading.
const noise = /* glsl */ `
vec3 mod289(vec3 x){return x-floor(x*(1.0/289.0))*289.0;}
vec4 mod289(vec4 x){return x-floor(x*(1.0/289.0))*289.0;}
vec4 permute(vec4 x){return mod289(((x*34.0)+1.0)*x);}
vec4 taylorInvSqrt(vec4 r){return 1.79284291400159-0.85373472095314*r;}
float snoise(vec3 v){
  const vec2 C=vec2(1.0/6.0,1.0/3.0); const vec4 D=vec4(0.0,0.5,1.0,2.0);
  vec3 i=floor(v+dot(v,C.yyy)); vec3 x0=v-i+dot(i,C.xxx);
  vec3 g=step(x0.yzx,x0.xyz); vec3 l=1.0-g; vec3 i1=min(g.xyz,l.zxy); vec3 i2=max(g.xyz,l.zxy);
  vec3 x1=x0-i1+C.xxx; vec3 x2=x0-i2+C.yyy; vec3 x3=x0-D.yyy;
  i=mod289(i);
  vec4 p=permute(permute(permute(i.z+vec4(0.0,i1.z,i2.z,1.0))+i.y+vec4(0.0,i1.y,i2.y,1.0))+i.x+vec4(0.0,i1.x,i2.x,1.0));
  float n_=0.142857142857; vec3 ns=n_*D.wyz-D.xzx;
  vec4 j=p-49.0*floor(p*ns.z*ns.z); vec4 x_=floor(j*ns.z); vec4 y_=floor(j-7.0*x_);
  vec4 x=x_*ns.x+ns.yyyy; vec4 y=y_*ns.x+ns.yyyy; vec4 h=1.0-abs(x)-abs(y);
  vec4 b0=vec4(x.xy,y.xy); vec4 b1=vec4(x.zw,y.zw);
  vec4 s0=floor(b0)*2.0+1.0; vec4 s1=floor(b1)*2.0+1.0; vec4 sh=-step(h,vec4(0.0));
  vec4 a0=b0.xzyw+s0.xzyw*sh.xxyy; vec4 a1=b1.xzyw+s1.xzyw*sh.zzww;
  vec3 p0=vec3(a0.xy,h.x); vec3 p1=vec3(a0.zw,h.y); vec3 p2=vec3(a1.xy,h.z); vec3 p3=vec3(a1.zw,h.w);
  vec4 norm=taylorInvSqrt(vec4(dot(p0,p0),dot(p1,p1),dot(p2,p2),dot(p3,p3)));
  p0*=norm.x; p1*=norm.y; p2*=norm.z; p3*=norm.w;
  vec4 m=max(0.6-vec4(dot(x0,x0),dot(x1,x1),dot(x2,x2),dot(x3,x3)),0.0); m=m*m;
  return 42.0*dot(m*m,vec4(dot(p0,x0),dot(p1,x1),dot(p2,x2),dot(p3,x3)));
}`;

export const vertexShader = /* glsl */ `
uniform float uTime; uniform float uAmp; uniform float uFreq; uniform float uLevel; uniform float uPoke; uniform float uSwirl;
varying vec3 vNormal; varying vec3 vViewPos; varying float vDisp;
${noise}
float disp(vec3 p){
  float t=uTime;
  vec3 q=p; float a=uSwirl*sin(t*0.7+p.y*2.0); q.xz=mat2(cos(a),-sin(a),sin(a),cos(a))*q.xz;
  float d=snoise(q*uFreq+vec3(t*0.35,t*0.27,t*0.21))*uAmp;
  d+=snoise(q*uFreq*2.3-vec3(t*0.5))*uAmp*0.32;
  d+=snoise(q*3.4+vec3(t*2.2))*uLevel*0.16;
  d+=sin(length(p.xy-vec2(0.15,0.25))*14.0-t*9.0)*uPoke*0.05;
  return d;
}
vec3 displaced(vec3 p){ vec3 n=normalize(p); return n*(1.0+disp(n)); }
void main(){
  vec3 p=normalize(position);
  vec3 tangent=normalize(abs(p.y)<0.99?cross(p,vec3(0.0,1.0,0.0)):cross(p,vec3(1.0,0.0,0.0)));
  vec3 bitangent=normalize(cross(p,tangent));
  float e=0.012;
  vec3 d0=displaced(p); vec3 d1=displaced(p+tangent*e); vec3 d2=displaced(p+bitangent*e);
  vec3 n=normalize(cross(d1-d0,d2-d0)); if(dot(n,p)<0.0) n=-n;
  vDisp=length(d0)-1.0;
  vec4 mv=modelViewMatrix*vec4(d0,1.0);
  vViewPos=mv.xyz; vNormal=normalize(normalMatrix*n);
  gl_Position=projectionMatrix*mv;
}`;

export const fragmentShader = /* glsl */ `
uniform float uTime; uniform vec3 uC1; uniform vec3 uC2; uniform vec3 uC3; uniform float uIri; uniform float uGlow;
varying vec3 vNormal; varying vec3 vViewPos; varying float vDisp;
void main(){
  vec3 N=normalize(vNormal); vec3 V=normalize(-vViewPos);
  float ndv=max(dot(N,V),0.0); float fres=pow(1.0-ndv,2.3);
  vec3 L=normalize(vec3(0.45,0.85,0.65)); vec3 L2=normalize(vec3(-0.7,-0.2,0.5));
  float diff=max(dot(N,L),0.0)*0.55+0.45; float fill=max(dot(N,L2),0.0)*0.18;
  float spec=pow(max(dot(reflect(-L,N),V),0.0),48.0)*0.55+pow(max(dot(reflect(-L,N),V),0.0),10.0)*0.12;
  vec3 base=mix(uC1,uC2,smoothstep(-0.25,0.55,vDisp*3.2+N.y*0.45+N.x*0.15));
  vec3 iri=0.5+0.5*cos(6.28318*(vec3(0.0,0.33,0.67)+fres*1.1+N.x*0.25+uTime*0.04));
  iri=mix(iri,vec3(1.0),0.35);
  vec3 col=base*(diff+fill);
  col+=mix(uC3,iri,uIri)*fres*0.85;
  col+=uC2*0.12*(1.0-diff);           // warm subsurface
  col+=spec*vec3(1.0,0.97,0.93);
  col+=uGlow*0.08*uC3;
  gl_FragColor=vec4(col,1.0);
}`;
