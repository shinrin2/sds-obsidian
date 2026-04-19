lmcache并不维护一个req -> chunk hash的表；他只是存下chunk hash
在lmcache看来，不同的request并不重要，只要是一样的block hash，那么chunk hash就是一样的，这样的话他们只用维护很多chunk hash即可，并不用管1个request内有多少chunk，chunk hash分别是什么。